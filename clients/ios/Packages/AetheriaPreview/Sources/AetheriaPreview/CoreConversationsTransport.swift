import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public protocol CoreConversationsTransporting: Sendable {
    func page(scope: CorePreviewScope, cursor: CoreConversationsCursor?) async throws -> CoreConversationsPageEnvelope
}

/// Read-only access to the current character's active conversation directory.
public struct CoreConversationsTransport: CoreConversationsTransporting {
    private let configuration: CorePreviewConfiguration
    public init(configuration: CorePreviewConfiguration) { self.configuration = configuration }

    public func page(scope: CorePreviewScope, cursor: CoreConversationsCursor?) async throws -> CoreConversationsPageEnvelope {
        guard scope.valid, scope.bridgeID == configuration.bridgeID,
              cursor.map({ $0.matches(scope) && $0.filterState == "active" }) ?? true else { throw CorePreviewError.invalidResponse }
        var body: [String: Any] = ["bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
                                   "character_id": scope.characterID, "conversation_id": scope.conversationID]
        if let cursor { body["cursor"] = try CoreHistoryWire.object(cursor.opaqueJSON) }
        else { body["cursor"] = NSNull() }
        let url = configuration.baseURL.appendingPathComponent("ios07").appendingPathComponent("conversations")
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.httpMethod = "POST"
        request.setValue("Bearer \(configuration.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        guard (request.httpBody?.count ?? 0) <= 32 * 1024 else { throw CorePreviewError.invalidResponse }
        let (data, response) = try await CorePreviewBoundedRequest().run(request, makeConfiguration: { .ephemeral })
        guard response.statusCode == 200 else { throw CoreConversationsWire.serverCode(data, status: response.statusCode) }
        return try CoreConversationsWire.decodePage(data, scope: scope, cursor: cursor)
    }
}
