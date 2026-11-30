import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public protocol CoreHistoryTransporting: Sendable {
    func page(scope: CorePreviewScope, cursor: CoreHistoryCursor?) async throws -> CoreHistoryPageEnvelope
    func status(scope: CorePreviewScope) async throws -> CoreHistoryStatusEnvelope
}

/// Read-only additions to the owned loopback bridge. Shares the operation
/// transport's bounded, redirect-refusing URLSession collector.
public struct CoreHistoryTransport: CoreHistoryTransporting {
    private let configuration: CorePreviewConfiguration

    public init(configuration: CorePreviewConfiguration) { self.configuration = configuration }

    public func page(scope: CorePreviewScope, cursor: CoreHistoryCursor?) async throws -> CoreHistoryPageEnvelope {
        var body = try scopeBody(scope)
        if let cursor {
            guard cursor.matches(scope) else { throw CorePreviewError.invalidResponse }
            body["cursor"] = try CoreHistoryWire.object(cursor.opaqueJSON)
        } else { body["cursor"] = NSNull() }
        let data = try await request(path: "history", body: body)
        return try CoreHistoryWire.decodePage(data, scope: scope, cursor: cursor)
    }

    public func status(scope: CorePreviewScope) async throws -> CoreHistoryStatusEnvelope {
        let data = try await request(path: "history-status", body: scopeBody(scope))
        return try CoreHistoryWire.decodeStatus(data, scope: scope)
    }

    private func scopeBody(_ scope: CorePreviewScope) throws -> [String: Any] {
        guard scope.valid, scope.bridgeID == configuration.bridgeID else { throw CorePreviewError.invalidResponse }
        return ["bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
                "character_id": scope.characterID, "conversation_id": scope.conversationID]
    }

    private func request(path: String, body: [String: Any]) async throws -> Data {
        let url = configuration.baseURL.appendingPathComponent("ios04").appendingPathComponent(path)
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.httpMethod = "POST"
        request.setValue("Bearer \(configuration.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        guard (request.httpBody?.count ?? 0) <= 32 * 1024 else { throw CorePreviewError.invalidResponse }
        let (data, response) = try await CorePreviewBoundedRequest().run(request, makeConfiguration: { .ephemeral })
        guard response.statusCode == 200 else { throw CorePreviewWire.serverCode(data, status: response.statusCode) }
        return data
    }
}
