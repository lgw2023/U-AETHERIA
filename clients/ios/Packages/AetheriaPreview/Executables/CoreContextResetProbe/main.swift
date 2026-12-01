import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
import AetheriaPreview

private struct ProbeFailure: Error { let step: String }

@main
@MainActor
struct CoreContextResetProbe {
    static func main() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let encoded = env["AETHERIA_CORE_RESET_CONFIG_BASE64"],
              let fixture = env["AETHERIA_CORE_RESET_FIXTURE"],
              let info = try JSONSerialization.jsonObject(with: Data(fixture.utf8)) as? [String: Any],
              let bID = info["conversation_b_id"] as? String
        else { throw ProbeFailure(step: "fixture") }

        let configuration = try CorePreviewConfiguration(base64Encoded: encoded)
        let chat = CorePreviewTransport(configuration: configuration)
        let history = CoreHistoryTransport(configuration: configuration)
        let scope = try await chat.session().scope
        let b = CoreConversationTarget(scope: scope, conversationID: bID)
        let historyB = try await history.page(scope: b.scope, cursor: nil)
        var observations = [[String: Any]]()
        var confirmed: CoreResetCommand?
        let client = CoreContextResetClient(configuration: configuration) { state in
            if let command = state.pending { confirmed = command }
        }
        client.bind(scope: scope, active: true, online: true)

        func collect(_ kind: String) throws {
            let state = client.state
            guard let scope = state.scope else { throw ProbeFailure(step: kind) }
            var row: [String: Any] = ["kind": kind, "pending": state.pending != nil, "owner_id": scope.ownerID,
                "bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration, "character_id": scope.characterID,
                "conversation_id": scope.conversationID, "is_archived": state.isArchived]
            row["error"] = state.error
            if let preview = state.preview {
                var value = try payload(preview.versions)
                value["owner_id"] = scope.ownerID
                value["character_id"] = scope.characterID
                value["conversation_id"] = scope.conversationID
                value["character_name"] = preview.characterName
                value["title"] = preview.title as Any? ?? NSNull()
                value["number"] = preview.number
                value["pending"] = preview.pending
                row["preview"] = value
            }
            if let confirmed {
                row["request_key"] = confirmed.requestKey
                row["payload"] = try payload(confirmed.versions)
            }
            if let result = state.result {
                row["result_key"] = result.requestKey
                row["receipt"] = try json(result.receipt)
                row["current"] = try json(result.current)
            }
            observations.append(row)
        }

        func preview(_ label: String) async throws {
            guard client.preview() else { throw ProbeFailure(step: label) }
            try await wait(label) { client.state.preview != nil }
            try collect(label)
        }

        try await preview("cancel-preview")
        client.dismissPreview()
        try collect("cancelled")
        try await preview("conflict-preview")
        guard client.confirm() else { throw ProbeFailure(step: "confirm conflict") }
        try await wait("CAS conflict") { client.state.error == "version_conflict" && client.state.pending == nil }
        try collect("conflict")

        try await preview("normal-preview")
        guard let normalPreview = client.state.preview else { throw ProbeFailure(step: "normal preview") }
        var wrongPermission = try payload(normalPreview.versions)
        wrongPermission["expected_permission_version"] = normalPreview.versions.permission + 1
        wrongPermission["request_key"] = "negative-permission-" + UUID().uuidString.lowercased()
        try await reject(configuration, path: "reset", scope: scope, extra: wrongPermission,
                         status: 409, code: "version_conflict")
        guard client.confirm() else { throw ProbeFailure(step: "normal confirm") }
        try await wait("normal") { client.state.pending == nil && client.state.result != nil }
        try collect("normal")

        let operation = "ios09-probe-" + UUID().uuidString.lowercased()
        _ = try await chat.submit(scope: scope, operationID: operation, text: "ios09 new generation")
        let deadline = Date().addingTimeInterval(12)
        while try await chat.snapshot(scope: scope, operationID: operation).operation?.turnState != "completed" {
            guard Date() < deadline else { throw ProbeFailure(step: "new operation") }
            try await Task.sleep(nanoseconds: 40_000_000)
        }
        let historyA = try await history.page(scope: scope, cursor: nil)
        guard historyA.page.items.contains(where: { $0.content == "ios09 legacy alpha" }),
              historyA.page.items.contains(where: { $0.operation == operation }),
              try await history.page(scope: b.scope, cursor: nil).page == historyB.page
        else { throw ProbeFailure(step: "history isolation") }

        try await preview("loss-preview")
        guard client.confirm() else { throw ProbeFailure(step: "confirm loss") }
        try await wait("transport loss") { client.state.pending != nil && client.state.error == "reset_unknown" }
        try collect("unknown")
        guard let original = client.state.pending else { throw ProbeFailure(step: "immutable pending") }
        var originalPayload = try payload(original.versions)
        originalPayload["request_key"] = original.requestKey
        try await reject(configuration, path: "reset", scope: scope, extra: originalPayload, status: 409, code: "stale_core")
        client.bind(scope: scope, active: false, online: false)
        try collect("offline")
        let currentScope = try await chat.session().scope
        guard currentScope.coreGeneration != scope.coreGeneration else { throw ProbeFailure(step: "Core restart") }
        client.bind(scope: currentScope, active: true, online: true)
        try collect("reconnected")
        guard client.state.pending == original, client.recover() else { throw ProbeFailure(step: "recover original") }
        try await wait("recovered") { client.state.pending == nil && client.state.result?.requestKey == original.requestKey }
        try collect("recovered")

        try await reject(configuration, path: "reset-preview", scope: currentScope,
                         extra: ["character_id": "foreign-role"], status: 403, code: "scope_mismatch")
        try await reject(configuration, path: "reset-preview", scope: currentScope,
                         extra: [:], status: 409, code: "archived")
        originalPayload["expected_user_seq"] = original.versions.userSequence + 1
        try await reject(configuration, path: "reset", scope: currentScope, extra: originalPayload,
                         status: 409, code: "id_conflict")

        let output: [String: Any] = ["scenario": "reset-network", "observations": observations,
            "checks": ["new_operation": operation, "archived_preview": "archived", "foreign_role": "scope_mismatch",
                       "history_a": historyA.page.items.map(\.seq), "history_b": historyB.page.items.map(\.seq)]]
        let data = try JSONSerialization.data(withJSONObject: output, options: [.sortedKeys])
        print("IOS09_RESET_PROBE_RESULT \(String(decoding: data, as: UTF8.self))")
    }

    private static func wait(_ step: String, until finished: () -> Bool) async throws {
        let deadline = Date().addingTimeInterval(12)
        while !finished() {
            guard Date() < deadline else { throw ProbeFailure(step: step) }
            try await Task.sleep(nanoseconds: 20_000_000)
        }
    }

    private static func json(_ value: some Encodable) throws -> Any {
        try JSONSerialization.jsonObject(with: JSONEncoder().encode(value))
    }

    private static func payload(_ value: CoreResetVersions) throws -> [String: Any] {
        guard let row = try json(value) as? [String: Any] else { throw ProbeFailure(step: "encode CAS") }
        return row
    }

    private static func reject(_ config: CorePreviewConfiguration, path: String, scope: CorePreviewScope,
                               extra: [String: Any], status: Int, code: String) async throws {
        let scopeFields: [String: Any] = ["bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
            "conversation_id": scope.conversationID, "character_id": scope.characterID]
        let body = scopeFields.merging(extra) { _, negative in negative }
        var request = URLRequest(url: config.baseURL.appendingPathComponent("ios09").appendingPathComponent(path),
                                 timeoutInterval: 5)
        request.httpMethod = "POST"
        request.setValue("Bearer \(config.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await URLSession(configuration: .ephemeral).data(for: request)
        let payload = try JSONSerialization.jsonObject(with: data) as? [String: [String: String]]
        guard (response as? HTTPURLResponse)?.statusCode == status, payload?["error"]?["code"] == code
        else { throw ProbeFailure(step: code) }
    }
}
