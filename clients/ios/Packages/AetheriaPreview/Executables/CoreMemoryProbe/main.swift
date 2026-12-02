import AetheriaPreview
import Foundation

private struct Failure: Error { let step: String }
private struct Fixture: Decodable {
    let candidate, reject, undelivered, peer, other, secondary: String
}

@main @MainActor
struct CoreMemoryProbe {
    static func main() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let encoded = env["AETHERIA_CORE_MEMORY_CONFIG_BASE64"],
            let fixture = env["AETHERIA_CORE_MEMORY_FIXTURE"]
        else { throw Failure(step: "configuration") }
        let f = try JSONDecoder().decode(Fixture.self, from: Data(fixture.utf8))
        let config = try CorePreviewConfiguration(base64Encoded: encoded)
        let chat = CorePreviewTransport(configuration: config)
        var anchor = try await chat.session().scope
        let trace = CoreRoleTrace()
        let transport = CoreMemoryTransport(configuration: config, observe: { trace.append($0) })
        let client = CoreMemoryClient(transport: transport)
        client.bind(anchor)
        func check(_ result: Bool, _ step: String) throws {
            if !result { throw Failure(step: step + ": " + client.message) }
        }
        func choose(_ candidate: Bool, _ id: String? = nil, _ content: String? = nil) async throws -> CoreMemoryRow
        {
            await client.list(candidates: candidate)
            guard
                let row = client.rows.first(where: {
                    (id == nil || $0.id == id) && (content == nil || $0.content == content)
                })
            else { throw Failure(step: "list " + (id ?? content ?? "active") + client.message) }
            await client.select(row)
            try check(client.selected?.id == row.id, "choose")
            return row
        }
        func act(_ action: CoreMemoryAction, text: String? = nil) async throws {
            if let text { client.draft = text }
            try await client.confirm(client.prepare(action))
            try check(client.pending == nil && client.message.contains("确认"), action.rawValue)
        }
        await client.list(candidates: false)
        try check(client.permission != nil && client.rows.isEmpty, "pending excluded")
        _ = try await choose(true, f.candidate)
        await client.evidence()
        try check(client.sources.count == 10 && client.nextSource != nil, "first evidence")
        await client.evidence(more: true)
        try check(client.sources.count == 1 && client.nextSource == nil, "second evidence")
        let original = try client.prepare(.accept)
        await client.confirm(original)
        try check(client.pending == original, "lost response")
        anchor = try await chat.session().scope
        client.bind(anchor)
        await client.recover()
        try check(client.pending == nil && client.message.contains("确认提交"), "recovered")
        let first = try await choose(false)
        try check(first.version == 1 && first.content == "喜欢：咖啡", "version one")
        await client.evidence()
        try check(client.sources.count == 10, "approved memory sources")
        var filter = CoreMemoryQuery()
        filter.keyword = "咖啡"
        filter.type = first.memoryType
        filter.subject = first.subjectActorId
        await client.list(candidates: false, query: filter)
        try check(client.rows == [first], "combined filters")
        filter.keyword = "absent"
        await client.list(candidates: false, query: filter)
        try check(client.permission != nil && client.rows.isEmpty, "keyword exclusion")
        let conflict = try await choose(true, nil, "喜欢：绿茶")
        try check(client.selected?.conflicts?.first?.memoryId == first.id, "same-topic conflict")
        try await act(.edit, text: "喜欢：红茶")
        _ = try await choose(true, conflict.id, "喜欢：红茶")
        try await act(.update)
        let second = try await choose(false, first.id, "喜欢：红茶")
        try check(second.version == 2, "version two")
        try await act(.correct, text: "喜欢：茶")
        let third = try await choose(false, first.id, "喜欢：茶")
        try check(third.version == 3, "version three")
        let directory = CoreRolesTransport(configuration: config)
        let roles = try await directory.roles(source: anchor, cursor: nil).items
        var historyScopes = [anchor]
        for (roleID, chatID) in [(anchor.characterID, f.secondary), (f.peer, f.other)] {
            guard let role = roles.first(where: { $0.id == roleID }),
                let item = try await directory.conversations(source: anchor, role: role, cursor: nil).items.first(
                    where: { $0.id == chatID })
            else { throw Failure(step: "select workspace") }
            let scoped = try await directory.select(source: anchor, role: role, item: item).scope
            if roleID == anchor.characterID { historyScopes.append(scoped) }
            client.bind(scoped)
            await client.list(candidates: false)
            try check(
                client.permission != nil && client.rows == (roleID == anchor.characterID ? [third] : []),
                "role authority")
        }
        client.bind(anchor)
        _ = try await choose(false, first.id)
        try await act(.forget)
        await client.list(candidates: false)
        try check(client.permission != nil && client.rows.isEmpty, "suppressed")
        let history = CoreHistoryTransport(configuration: config)
        var historyPages = [[String: Any]]()
        for scope in historyScopes {
            var cursor: CoreHistoryCursor?
            repeat {
                let page = try await history.page(scope: scope, cursor: cursor).page
                guard
                    var object = try JSONSerialization.jsonObject(with: JSONEncoder().encode(page))
                        as? [String: Any]
                else { throw Failure(step: "original history") }
                object.removeValue(forKey: "older")
                object.removeValue(forKey: "newer")
                historyPages.append(object)
                cursor = page.older
            } while cursor != nil
        }
        _ = try await choose(true, f.reject)
        try await act(.reject)
        _ = try await choose(true, f.undelivered)
        let missing = try client.prepare(.reject)
        await client.confirm(missing)
        await client.recover()
        try check(client.pending == missing && client.message.contains("仍未知"), "unknown")
        await client.recover()
        try check(client.pending == nil && client.message.contains("未提交"), "retired")
        let record: [String: Any] = [
            "bridge_id": anchor.bridgeID, "history": historyPages,
            "observations": try JSONSerialization.jsonObject(with: Data(trace.json().utf8)),
        ]
        let data = try JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
        print("IOS11_MEMORY_PROBE_RESULT " + String(decoding: data, as: UTF8.self))
    }
}
