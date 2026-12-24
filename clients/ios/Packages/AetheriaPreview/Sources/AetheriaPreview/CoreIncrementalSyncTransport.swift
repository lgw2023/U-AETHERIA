import Foundation
#if canImport(FoundationNetworking)
    import FoundationNetworking
#endif

public protocol CoreIncrementalSyncTransporting: Sendable {
    func snapshot(
        scope: CorePreviewScope,
        pairingID: String,
        localProgress: CoreSyncLocalProgress?,
        allowResync: Bool
    ) async throws -> CoreSyncSnapshot

    func page(
        scope: CorePreviewScope,
        pairingID: String,
        cursor: CoreSyncCursor,
        limit: Int,
        localProgress: CoreSyncLocalProgress
    ) async throws -> CoreSyncPage

    func acknowledge(
        scope: CorePreviewScope,
        pairingID: String,
        confirmedSeq: Int,
        stateDigest: String
    ) async throws -> CoreSyncAckReceipt
}

public struct CoreIncrementalSyncTransport: CoreIncrementalSyncTransporting {
    private let configuration: CorePreviewConfiguration

    public init(configuration: CorePreviewConfiguration) {
        self.configuration = configuration
    }

    public func snapshot(
        scope: CorePreviewScope,
        pairingID: String,
        localProgress: CoreSyncLocalProgress?,
        allowResync: Bool
    ) async throws -> CoreSyncSnapshot {
        guard CorePreviewConfiguration.safeIdentifier(pairingID), pairingID.utf8.count <= 64 else {
            throw CorePreviewError.invalidResponse
        }
        var body = try scopeBody(scope)
        body["pairing_id"] = pairingID
        body["allow_resync"] = allowResync
        body["local_progress"] = localProgress?.jsonObject ?? NSNull()
        let data = try await send(path: "sync-snapshot", body: body)
        return try CoreSyncWire.decodeSnapshot(data, scope: scope)
    }

    public func page(
        scope: CorePreviewScope,
        pairingID: String,
        cursor: CoreSyncCursor,
        limit: Int,
        localProgress: CoreSyncLocalProgress
    ) async throws -> CoreSyncPage {
        guard CorePreviewConfiguration.safeIdentifier(pairingID), pairingID.utf8.count <= 64,
            cursor.matches(scope: scope, pairingID: pairingID),
            (1...32).contains(limit),
            localProgress.confirmedSeq == cursor.sequenceNo
        else { throw CorePreviewError.invalidResponse }
        var body = try scopeBody(scope)
        body["pairing_id"] = pairingID
        body["cursor"] = try CoreHistoryWire.object(cursor.opaqueJSON)
        body["limit"] = limit
        body["local_progress"] = localProgress.jsonObject
        let data = try await send(path: "sync-page", body: body)
        return try CoreSyncWire.decodePage(data, scope: scope)
    }

    public func acknowledge(
        scope: CorePreviewScope,
        pairingID: String,
        confirmedSeq: Int,
        stateDigest: String
    ) async throws -> CoreSyncAckReceipt {
        guard CorePreviewConfiguration.safeIdentifier(pairingID), pairingID.utf8.count <= 64,
            confirmedSeq >= 0, CoreSyncWire.isHex64(stateDigest)
        else { throw CorePreviewError.invalidResponse }
        var body = try scopeBody(scope)
        body["pairing_id"] = pairingID
        body["confirmed_seq"] = confirmedSeq
        body["state_digest"] = stateDigest
        let data = try await send(path: "sync-ack", body: body)
        return try CoreSyncWire.decodeAck(data, scope: scope)
    }

    private func scopeBody(_ scope: CorePreviewScope) throws -> [String: Any] {
        guard scope.valid, scope.bridgeID == configuration.bridgeID else {
            throw CorePreviewError.invalidResponse
        }
        return [
            "bridge_id": scope.bridgeID,
            "core_generation": scope.coreGeneration,
            "character_id": scope.characterID,
            "conversation_id": scope.conversationID,
        ]
    }

    private func send(path: String, body: [String: Any]) async throws -> Data {
        let url = configuration.baseURL.appendingPathComponent("ios14").appendingPathComponent(path)
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        req.httpMethod = "POST"
        req.setValue("Bearer \(configuration.token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        guard (req.httpBody?.count ?? 0) <= 32 * 1024 else { throw CorePreviewError.invalidResponse }
        let (data, response) = try await CorePreviewBoundedRequest().run(req, makeConfiguration: { .ephemeral })
        if response.statusCode != 200 {
            if let root = try? CoreHistoryWire.object(data),
                let err = root["error"] as? [String: String],
                let code = err["code"],
                CorePreviewConfiguration.safeIdentifier(code)
            {
                throw CorePreviewError.server(status: response.statusCode, code: code)
            }
            throw CorePreviewWire.serverCode(data, status: response.statusCode)
        }
        return data
    }
}
