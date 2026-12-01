import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public protocol CoreHistorySearchTransporting: Sendable {
    func search(scope: CorePreviewScope, query: String, speaker: CoreHistorySearchSpeaker,
                cursor: CoreHistorySearchCursor?) async throws -> CoreHistorySearchEnvelope
    func locate(scope: CorePreviewScope, target: CoreHistorySearchTarget,
                cursor: CoreHistoryCursor?) async throws -> CoreHistoryLocationEnvelope
}

/// The private fixed-conversation search adapter; all network collection and
/// redirect/size limits remain in the existing CorePreviewBoundedRequest.
public struct CoreHistorySearchTransport: CoreHistorySearchTransporting {
    private let configuration: CorePreviewConfiguration

    public init(configuration: CorePreviewConfiguration) { self.configuration = configuration }

    public func search(scope: CorePreviewScope, query: String, speaker: CoreHistorySearchSpeaker,
                       cursor: CoreHistorySearchCursor?) async throws -> CoreHistorySearchEnvelope {
        let normalized = try CoreHistorySearchQuery.normalize(query)
        var body = try scopeBody(scope)
        body["query"] = normalized
        body["speaker"] = speaker.rawValue
        if let cursor {
            guard cursor.matches(scope, query: normalized, speaker: speaker) else { throw CorePreviewError.invalidResponse }
            body["cursor"] = try CoreHistoryWire.object(cursor.opaqueJSON)
        } else { body["cursor"] = NSNull() }
        let data = try await request(path: "history-search", body: body)
        return try CoreHistorySearchWire.decodeSearch(data, scope: scope, query: normalized, speaker: speaker, cursor: cursor)
    }

    public func locate(scope: CorePreviewScope, target: CoreHistorySearchTarget,
                       cursor: CoreHistoryCursor?) async throws -> CoreHistoryLocationEnvelope {
        guard target.matches(scope) else { throw CorePreviewError.invalidResponse }
        if let cursor {
            guard cursor.matches(scope), cursor.lifecycle == target.lifecycle, cursor.permission == target.permission,
                  cursor.asOf <= target.asOf else { throw CorePreviewError.invalidResponse }
        }
        var body = try scopeBody(scope)
        body["target"] = try CoreHistoryWire.object(target.opaqueJSON)
        if let cursor { body["cursor"] = try CoreHistoryWire.object(cursor.opaqueJSON) }
        else { body["cursor"] = NSNull() }
        let data = try await request(path: "history-locate", body: body)
        return try CoreHistorySearchWire.decodeLocation(data, scope: scope, target: target, cursor: cursor)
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
