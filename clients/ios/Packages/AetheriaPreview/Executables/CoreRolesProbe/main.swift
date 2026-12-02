import Foundation
import AetheriaPreview

private struct ProbeFailure: Error { let step: String }

@main @MainActor
struct CoreRolesProbe {
    static func main() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let encoded = env["AETHERIA_CORE_ROLES_CONFIG_BASE64"], let fixture = env["AETHERIA_CORE_ROLES_FIXTURE"],
              let info = try JSONSerialization.jsonObject(with: Data(fixture.utf8)) as? [String: Any],
              let aID = info["a1"] as? String, let b = info["b"] as? String, let empty = info["empty"] as? String,
              let b1 = info["b1"] as? String, let b2 = info["b2"] as? String, let seeds = info["seeds"] as? [String]
        else { throw ProbeFailure(step: "fixture") }
        let configuration = try CorePreviewConfiguration(base64Encoded: encoded)
        let trace = CoreRoleTrace()
        let roles = CoreRolesTransport(configuration: configuration, observe: { trace.append($0) })
        let chat = CorePreviewTransport(configuration: configuration)
        let history = CoreHistoryTransport(configuration: configuration)
        var source = try await chat.session().scope
        let a = source.characterID
        var bindings = [source.conversationID]
        var vault = CoreConversationDrafts()
        var draft = "alpha draft"
        var workspace: CorePreviewClient?

        func directory() async throws -> [String: CoreRole] {
            var cursor: CoreRolesCursor?
            var found = [String: CoreRole]()
            repeat {
                let page = try await roles.roles(source: source, cursor: cursor)
                for role in page.items {
                    guard found.updateValue(role, forKey: role.id) == nil else { throw ProbeFailure(step: "duplicate role") }
                }
                cursor = page.next
            } while cursor != nil
            return found
        }
        func select(_ role: CoreRole, _ id: String) async throws {
            let page = try await roles.conversations(source: source, role: role, cursor: nil)
            guard let item = page.items.first(where: { $0.id == id }) else { throw ProbeFailure(step: "conversation") }
            let selected = try await roles.select(source: source, role: role, item: item)
            let change = try vault.preparingSelection(selected, from: source, currentDraft: draft)
            let next = try CorePreviewClient(configuration: configuration, selected: selected) { _ in }
            guard let scope = next.state.scope, next.state.canSend, next.state.operationID == nil,
                  scope == selected.scope else { throw ProbeFailure(step: "new workspace") }
            workspace?.retire()
            workspace = next
            vault = change.vault
            draft = change.draft
            source = scope
            bindings.append(scope.conversationID)
        }
        let initial = try await directory()
        guard let role = initial[b], let emptyRole = initial[empty], initial.count == 18,
              initial[a]?.displayName == role.displayName,
              try await roles.conversations(source: source, role: emptyRole, cursor: nil).items.isEmpty,
              try await history.page(scope: source, cursor: nil).page.items.contains(where: { $0.operation == seeds[0] })
        else { throw ProbeFailure(step: "initial directory") }
        do {
            try await select(role, b1)
            throw ProbeFailure(step: "accepted stale preview")
        } catch CorePreviewError.server(_, "version_conflict") {}
        guard bindings == [aID], draft == "alpha draft" else { throw ProbeFailure(step: "conflict") }
        try await select(role, b1)
        guard draft.isEmpty,
              Set(try await history.page(scope: source, cursor: nil).page.items.map(\.operation)) == [seeds[1]]
        else { throw ProbeFailure(step: "B scope") }
        let search = CoreHistorySearchTransport(configuration: configuration)
        let hits = try await search.search(scope: source, query: "role bravo history", speaker: .user, cursor: nil)
        guard let hit = hits.search.items.first,
              try await search.locate(scope: source, target: hit.target, cursor: nil).location.page.items.contains(where: { $0.operation == seeds[1] }),
              try await search.search(scope: source, query: "role alpha history", speaker: .user, cursor: nil).search.items.isEmpty
        else { throw ProbeFailure(step: "search scope") }
        let operation = UUID().uuidString.lowercased()
        _ = try await chat.submit(scope: source, operationID: operation, text: "role bravo explicit")
        let deadline = Date().addingTimeInterval(10)
        while try await chat.snapshot(scope: source, operationID: operation).operation?.turnState != "completed" {
            guard Date() < deadline else { throw ProbeFailure(step: "chat deadline") }
            try await Task.sleep(nanoseconds: 30_000_000)
        }
        draft = "bravo draft"
        try await select(role, b2)
        guard draft.isEmpty, try await history.page(scope: source, cursor: nil).page.items.isEmpty,
              let workspace else { throw ProbeFailure(step: "B second conversation") }
        let reset = CoreContextResetClient(configuration: configuration) { _ in }
        reset.bind(scope: source, active: true, online: true)
        guard reset.preview() else { throw ProbeFailure(step: "reset preview") }
        try await wait { reset.state.preview != nil }
        guard reset.confirm(), let command = reset.state.pending else { throw ProbeFailure(step: "reset confirmation") }
        try await wait { reset.state.error == "reset_unknown" }
        workspace.disconnect()
        reset.bind(scope: source, active: false, online: false)
        workspace.reconnectForContextReset(command)
        try await wait { workspace.state.connection == .online }
        guard let renewed = workspace.state.scope, renewed.characterID == b, renewed.conversationID == b2,
              renewed.coreGeneration != source.coreGeneration else { throw ProbeFailure(step: "restart identity") }
        reset.bind(scope: renewed, active: true, online: true)
        guard reset.state.pending == command, reset.recover() else { throw ProbeFailure(step: "pending reset retained") }
        try await wait { reset.state.result?.requestKey == command.requestKey }
        guard reset.state.result?.scope == renewed else { throw ProbeFailure(step: "replay scope") }
        source = renewed
        let current = try await directory()
        guard let back = current[a] else { throw ProbeFailure(step: "return role") }
        try await select(role, b1)
        guard draft == "bravo draft" else { throw ProbeFailure(step: "B original draft") }
        try await select(back, aID)
        do {
            _ = try await search.locate(scope: source, target: hit.target, cursor: nil)
            throw ProbeFailure(step: "foreign location")
        } catch CorePreviewError.invalidResponse {}
        do {
            _ = try await chat.snapshot(scope: source, operationID: operation)
            throw ProbeFailure(step: "foreign operation")
        } catch CorePreviewError.server(404, "not_found") {}
        guard draft == "alpha draft", bindings == [aID, b1, b2, b1, aID] else { throw ProbeFailure(step: "draft restore") }
        let output: [String: Any] = ["bridge_id": source.bridgeID, "bindings": bindings, "reset_key": command.requestKey, "operation": operation,
            "observations": try JSONSerialization.jsonObject(with: Data(trace.json().utf8))]
        let data = try JSONSerialization.data(withJSONObject: output, options: [.sortedKeys])
        print("IOS10_ROLES_PROBE_RESULT \(String(decoding: data, as: UTF8.self))")
    }

    static func wait(_ finished: () -> Bool) async throws {
        let deadline = Date().addingTimeInterval(15)
        while !finished() {
            guard Date() < deadline else { throw ProbeFailure(step: "state timeout") }
            try await Task.sleep(nanoseconds: 30_000_000)
        }
    }
}
