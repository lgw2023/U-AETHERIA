import Foundation
import CoreFoundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public enum CoreManagementAction: String, Equatable, Sendable {
    case create, rename, archive, restore
}

/// Immutable request. The transport may replace only the process generation
/// after an explicit same-authority reconnect; never the key, versions or text.
public struct CoreManagementCommand: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let action: CoreManagementAction
    public let requestKey: String
    public let targetID: String?
    public let expectedPermissionVersion: Int
    public let expectedRevision: Int?
    public let title: String?

    public init(scope: CorePreviewScope, action: CoreManagementAction,
                target: CoreConversationItem? = nil, permissionVersion: Int,
                title: String? = nil, requestKey: String = "ios08-\(UUID().uuidString.lowercased())") throws {
        guard scope.valid, permissionVersion > 0, Self.identifier(requestKey) else { throw CorePreviewError.invalidResponse }
        if let target {
            guard Self.identifier(target.conversationID) else { throw CorePreviewError.invalidResponse }
        }
        switch action {
        case .create:
            guard target == nil, title == nil else { throw CorePreviewError.invalidResponse }
        case .rename:
            guard target != nil, let title, Self.validTitle(title) else { throw CorePreviewError.invalidResponse }
        case .archive:
            guard let target, target.state == "active", target.conversationID != scope.conversationID,
                  title == nil else { throw CorePreviewError.invalidResponse }
        case .restore:
            guard let target, target.state == "archived", title == nil else { throw CorePreviewError.invalidResponse }
        }
        self.scope = scope
        self.action = action
        self.requestKey = requestKey
        targetID = target?.conversationID
        expectedPermissionVersion = permissionVersion
        expectedRevision = action == .rename ? target?.metadataRevision : target?.version
        self.title = title
    }

    static func identifier(_ value: String) -> Bool {
        CorePreviewConfiguration.safeIdentifier(value) && value.utf8.count <= 64
    }

    public static func canonicalTitle(_ raw: String) -> String? {
        let text = raw.trimmingCharacters(in: CharacterSet(charactersIn: " \t\r\n\u{3000}"))
        return text.isEmpty ? nil : text
    }

    public static func validTitle(_ raw: String) -> Bool {
        guard raw.unicodeScalars.count <= 4000 else { return false }
        guard let text = canonicalTitle(raw) else { return true }
        return text.unicodeScalars.count <= 80 && text.unicodeScalars.allSatisfy {
            $0.value >= 32 && !(127...159).contains($0.value) && $0.value != 0x2028 && $0.value != 0x2029
        }
    }

    public func canReplay(in current: CorePreviewScope) -> Bool {
        current.valid && scope.sameAuthority(as: current)
    }

    func payload() -> [String: Any] {
        var body: [String: Any] = ["request_key": requestKey, "expected_permission_version": expectedPermissionVersion]
        if let targetID { body["target_id"] = targetID }
        if let expectedRevision {
            body[action == .rename ? "expected_metadata_revision" : "expected_version"] = expectedRevision
        }
        if let title { body["title"] = title }
        return body
    }
}

public struct CoreManagementTarget: Equatable, Sendable {
    public let item: CoreConversationItem
    public let permissionVersion: Int
}

public struct CoreManagementResult: Equatable, Sendable {
    public let requestKey: String
    public let action: CoreManagementAction
    public let conversationID: String
    public let version: Int
    public let metadataRevision: Int
    public let state: String
    public let changed: Bool
    public let current: CoreConversationItem
}

enum CoreManagementWire {
    static func envelope(_ data: Data, scope: CorePreviewScope, fields: Set<String>) throws -> [String: Any] {
        guard data.count <= CorePreviewWire.maximumBytes else { throw CorePreviewError.responseTooLarge }
        let object = try CoreHistoryWire.object(data)
        try CoreHistoryWire.keys(object, CoreHistoryWire.envelopeKeys.union(fields))
        guard scope.valid, try CoreHistoryWire.integer(object["protocol"], minimum: 1) == 1,
              object["bridge_id"] as? String == scope.bridgeID, object["core_generation"] as? String == scope.coreGeneration,
              object["owner_id"] as? String == scope.ownerID, object["character_id"] as? String == scope.characterID,
              object["conversation_id"] as? String == scope.conversationID else { throw CorePreviewError.invalidResponse }
        return object
    }

    static func page(_ data: Data, scope: CorePreviewScope, filterState: String,
                     cursor: CoreConversationsCursor?) throws -> CoreConversationsPageEnvelope {
        let object = try envelope(data, scope: scope, fields: ["conversations"])
        guard let raw = object["conversations"] as? [String: Any],
              cursor.map({ $0.filterState == filterState }) ?? true else { throw CorePreviewError.invalidResponse }
        let page = try CoreConversationsPage(object: raw, filterState: filterState)
        guard page.parent.state == "active", page.validates(scope: scope, cursor: cursor)
        else { throw CorePreviewError.invalidResponse }
        return .init(scope: scope, page: page)
    }

    static func target(_ data: Data, scope: CorePreviewScope, id: String) throws -> CoreManagementTarget {
        let object = try envelope(data, scope: scope, fields: ["target", "permission_version"])
        guard let raw = object["target"] as? [String: Any], let state = raw["state"] as? String
        else { throw CorePreviewError.invalidResponse }
        let item = try CoreConversationItem(object: raw, expectedState: state)
        guard item.conversationID == id else { throw CorePreviewError.invalidResponse }
        return .init(item: item, permissionVersion: try CoreHistoryWire.integer(object["permission_version"], minimum: 1))
    }

    static func result(_ data: Data, scope: CorePreviewScope, command: CoreManagementCommand) throws -> CoreManagementResult {
        let object = try envelope(data, scope: scope, fields: ["request_key", "action", "receipt", "current"])
        guard command.canReplay(in: scope), object["request_key"] as? String == command.requestKey,
              object["action"] as? String == command.action.rawValue,
              let raw = object["receipt"] as? [String: Any], let row = object["current"] as? [String: Any],
              let state = raw["state"] as? String, ["active", "archived"].contains(state),
              let currentState = row["state"] as? String else { throw CorePreviewError.invalidResponse }
        try CoreHistoryWire.keys(raw, ["conversation_id", "state", "version", "metadata_revision", "changed"])
        let id = try CoreHistoryWire.identifier(raw["conversation_id"])
        let version = try CoreHistoryWire.integer(raw["version"], minimum: 1)
        let revision = try CoreHistoryWire.integer(raw["metadata_revision"], minimum: 1)
        // Foundation bridges JSON booleans to NSNumber; JSON type must remain a boolean.
        guard let flag = raw["changed"] as? NSNumber, CFGetTypeID(flag) == CFBooleanGetTypeID(),
              let changed = raw["changed"] as? Bool, CoreManagementCommand.identifier(id),
              command.targetID.map({ $0 == id }) ?? true else { throw CorePreviewError.invalidResponse }
        let current = try CoreConversationItem(object: row, expectedState: currentState)
        guard current.conversationID == id, current.version >= version, current.metadataRevision >= revision,
              current.version != version || current.state == state else { throw CorePreviewError.invalidResponse }
        let delta = changed ? 1 : 0
        switch command.action {
        case .create:
            guard changed, version == 1, revision == 1, state == "active" else { throw CorePreviewError.invalidResponse }
        case .rename:
            guard revision > delta, revision - delta == command.expectedRevision else { throw CorePreviewError.invalidResponse }
            if current.metadataRevision == revision, let title = command.title {
                let expected = CoreManagementCommand.canonicalTitle(title)
                guard current.title.map({ Data($0.utf8) }) == expected.map({ Data($0.utf8) })
                else { throw CorePreviewError.invalidResponse }
            }
        case .archive, .restore:
            guard version > delta, version - delta == command.expectedRevision,
                  state == (command.action == .archive ? "archived" : "active")
            else { throw CorePreviewError.invalidResponse }
        }
        return .init(requestKey: command.requestKey, action: command.action, conversationID: id,
                     version: version, metadataRevision: revision, state: state, changed: changed, current: current)
    }
}

public protocol CoreConversationManagementTransporting: Sendable {
    func page(scope: CorePreviewScope, filterState: String, cursor: CoreConversationsCursor?) async throws -> CoreConversationsPageEnvelope
    func target(scope: CorePreviewScope, id: String) async throws -> CoreManagementTarget
    func execute(scope: CorePreviewScope, command: CoreManagementCommand) async throws -> CoreManagementResult
}

public struct CoreConversationManagementTransport: CoreConversationManagementTransporting {
    private let configuration: CorePreviewConfiguration
    public init(configuration: CorePreviewConfiguration) { self.configuration = configuration }

    public func page(scope: CorePreviewScope, filterState: String, cursor: CoreConversationsCursor?) async throws -> CoreConversationsPageEnvelope {
        guard ["active", "archived"].contains(filterState),
              cursor.map({ $0.matches(scope) && $0.filterState == filterState }) ?? true
        else { throw CorePreviewError.invalidResponse }
        var extra: [String: Any] = ["filter_state": filterState, "cursor": NSNull()]
        if let cursor { extra["cursor"] = try CoreHistoryWire.object(cursor.opaqueJSON) }
        let data = try await request("conversations", scope: scope, extra: extra)
        return try CoreManagementWire.page(data, scope: scope, filterState: filterState, cursor: cursor)
    }

    public func target(scope: CorePreviewScope, id: String) async throws -> CoreManagementTarget {
        guard CoreManagementCommand.identifier(id) else { throw CorePreviewError.invalidResponse }
        let data = try await request("target", scope: scope, extra: ["target_id": id])
        return try CoreManagementWire.target(data, scope: scope, id: id)
    }

    public func execute(scope: CorePreviewScope, command: CoreManagementCommand) async throws -> CoreManagementResult {
        guard command.canReplay(in: scope) else { throw CorePreviewError.invalidResponse }
        let data = try await request(command.action.rawValue, scope: scope, extra: command.payload())
        return try CoreManagementWire.result(data, scope: scope, command: command)
    }

    private func request(_ path: String, scope: CorePreviewScope, extra: [String: Any]) async throws -> Data {
        guard scope.valid, scope.bridgeID == configuration.bridgeID else { throw CorePreviewError.invalidResponse }
        var body = extra
        body["bridge_id"] = scope.bridgeID
        body["core_generation"] = scope.coreGeneration
        body["character_id"] = scope.characterID
        body["conversation_id"] = scope.conversationID
        let url = configuration.baseURL.appendingPathComponent("ios08").appendingPathComponent(path)
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.httpMethod = "POST"
        request.setValue("Bearer \(configuration.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        guard (request.httpBody?.count ?? 0) <= 32 * 1024 else { throw CorePreviewError.invalidResponse }
        let (data, response) = try await CorePreviewBoundedRequest().run(request, makeConfiguration: { .ephemeral })
        guard response.statusCode == 200 else {
            if let object = try? CoreHistoryWire.object(data), let error = object["error"] as? [String: Any],
               let code = error["code"] as? String, ["version_conflict", "current_conversation", "management_limit"].contains(code) {
                throw CorePreviewError.server(status: response.statusCode, code: code)
            }
            throw CoreConversationsWire.serverCode(data, status: response.statusCode)
        }
        return data
    }
}
