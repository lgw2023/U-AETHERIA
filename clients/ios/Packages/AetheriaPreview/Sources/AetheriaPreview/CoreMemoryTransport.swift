import Foundation

#if canImport(FoundationNetworking)
    import FoundationNetworking
#endif

public enum CoreMemoryKind: String, Codable, CaseIterable, Sendable { case fact, summary, reflection, model }
public enum CoreMemoryAction: String, Codable, CaseIterable, Sendable {
    case accept, reject, edit, update, correct, forget

    var status: String {
        switch self {
        case .accept, .update: return "accepted"
        case .reject: return "rejected"
        case .edit: return "pending"
        case .correct: return "active"
        case .forget: return "suppressed_local"
        }
    }
    public var editsText: Bool { self == .edit || self == .correct }
}

public struct CoreMemoryQuery: Equatable, Sendable {
    public var keyword = ""
    public var type: CoreMemoryKind?
    public var subject: String?
    public init() {}
    var fields: [String: Any] {
        [
            "keyword": keyword, "memory_type": type?.rawValue as Any? ?? NSNull(),
            "subject_actor_id": subject as Any? ?? NSNull(),
        ]
    }
}

public struct CoreMemoryConflict: Decodable, Equatable, Sendable {
    public let kind: String
    public let candidateId: String?
    public let memoryId: String?
    public let version: Int?
}

public struct CoreMemoryRow: Decodable, Identifiable, Equatable, Sendable {
    public let id: String
    public let version: Int
    public let permissionVersion: Int
    public let status: String
    public let memoryType: CoreMemoryKind
    public let topic: String
    public let subjectActorId: String?
    public let content: String?
    public let blocks: [String]?
    public let conflicts: [CoreMemoryConflict]?
    public let assisted: Bool?

    public var candidate: Bool { blocks != nil }
}

public struct CoreMemorySource: Decodable, Identifiable, Equatable, Sendable {
    public let evidenceId: String
    public var id: String { evidenceId }
    public let sourceEventId: String
    public let conversationId: String
    public let messageId: String
    public let turnId: String
    public let actorId: String
    public let historySeq: Int
    public let sourceKind: String
    public let permissionVersion: Int
    public let quote: String?
}

public struct CoreMemoryCursor: Equatable, Sendable {
    let scope: CorePreviewScope
    let permission: Int
    let route: String
    let parameters: Data
    let raw: Data
}

public struct CoreMemoryPage<Item: Sendable>: Sendable {
    public let items: [Item]
    public let next: CoreMemoryCursor?
}

public struct CoreMemoryCommand: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let permission: Int
    public let target: String
    public let version: Int
    public let action: CoreMemoryAction
    public let content: String?
    public let key: String

    public init(
        scope: CorePreviewScope, permission: Int, row: CoreMemoryRow, action: CoreMemoryAction,
        content: String? = nil
    ) throws {
        guard Self.allows(scope, permission, row, action, content) else { throw CorePreviewError.invalidResponse }
        self.scope = scope
        self.permission = permission
        self.target = row.id
        self.version = row.version
        self.action = action
        self.content = content
        key = "ios11-" + UUID().uuidString.lowercased()
    }

    static func allows(
        _ scope: CorePreviewScope, _ permission: Int, _ row: CoreMemoryRow,
        _ action: CoreMemoryAction, _ content: String?
    ) -> Bool {
        return scope.valid && permission == row.permissionVersion && row.version > 0 && row.version < Int.max
            && (row.candidate
                ? [.accept, .reject, .edit, .update].contains(action) : [.correct, .forget].contains(action))
            && row.status == (row.candidate ? "pending" : "active") && (action == .reject || row.content != nil)
            && action.editsText == (content != nil)
            && (content.map({
                !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && $0.unicodeScalars.count <= 1200
            }) ?? true)
    }

    var fields: [String: Any] {
        var change: [String: Any] = ["action": action.rawValue, "expected_version": version]
        if let content { change["content"] = content }
        return ["request_key": key, "target_id": target, "change": change]
    }
}

public enum CoreMemoryOutcome: String, Sendable {
    case committed
    case notCommitted = "not_committed"
    case unknown
}

protocol CoreMemoryTransporting: Sendable {
    func status(_ scope: CorePreviewScope) async throws -> Int
    func candidates(_ scope: CorePreviewScope, _ permission: Int, after: CoreMemoryCursor?) async throws
        -> CoreMemoryPage<CoreMemoryRow>
    func search(_ scope: CorePreviewScope, _ permission: Int, query: CoreMemoryQuery, after: CoreMemoryCursor?)
        async throws -> CoreMemoryPage<CoreMemoryRow>
    func inspect(_ scope: CorePreviewScope, _ permission: Int, id: String) async throws -> CoreMemoryRow
    func evidence(_ scope: CorePreviewScope, _ permission: Int, target: CoreMemoryRow, after: CoreMemoryCursor?)
        async throws -> CoreMemoryPage<CoreMemorySource>
    func review(_ scope: CorePreviewScope, _ command: CoreMemoryCommand) async throws
    func outcome(_ scope: CorePreviewScope, _ command: CoreMemoryCommand) async throws -> CoreMemoryOutcome
}

public struct CoreMemoryTransport: CoreMemoryTransporting {
    private let config: CorePreviewConfiguration
    private let observe: (@Sendable (Data) -> Void)?
    public init(configuration: CorePreviewConfiguration, observe: (@Sendable (Data) -> Void)? = nil) {
        config = configuration
        self.observe = observe
    }

    private func request(
        _ route: String, _ scope: CorePreviewScope, _ permission: Int?, _ fields: [String: Any],
        _ keys: Set<String>, optionalReceipt: Bool = false
    ) async throws -> [String: Any] {
        guard scope.valid, scope.bridgeID == config.bridgeID else { throw CorePreviewError.invalidResponse }
        var body = fields
        body["bridge_id"] = scope.bridgeID
        body["core_generation"] = scope.coreGeneration
        body["character_id"] = scope.characterID
        body["conversation_id"] = scope.conversationID
        body["expected_permission_version"] = permission
        var req = URLRequest(url: config.baseURL.appendingPathComponent("ios11/" + route))
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer " + config.token, forHTTPHeaderField: "Authorization")
        req.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        guard req.httpBody!.count <= 32768 else { throw CorePreviewError.invalidResponse }
        let (data, response) = try await CorePreviewBoundedRequest().run(req, makeConfiguration: { .ephemeral })
        if response.statusCode != 200 {
            let object = try CoreHistoryWire.object(data)
            guard let error = object["error"] as? [String: String], let code = error["code"],
                CorePreviewConfiguration.safeIdentifier(code)
            else { throw CorePreviewError.invalidResponse }
            throw CorePreviewError.server(status: response.statusCode, code: code)
        }
        var expected = keys.union(["permission_version"])
        if optionalReceipt, try CoreHistoryWire.object(data)["outcome"] as? String == "committed" {
            expected.insert("receipt")
        }
        let root = try CoreManagementWire.envelope(data, scope: scope, fields: expected)
        let actual = try CoreHistoryWire.integer(root["permission_version"], minimum: 1)
        guard permission == nil || permission == actual else { throw CorePreviewError.invalidResponse }
        if let observe {
            observe(
                try JSONSerialization.data(
                    withJSONObject: ["route": route, "body": body, "reply": root], options: [.sortedKeys]))
        }
        return root
    }

    public func status(_ scope: CorePreviewScope) async throws -> Int {
        let root = try await request("status", scope, nil, [:], [])
        return try CoreHistoryWire.integer(root["permission_version"], minimum: 1)
    }

    private func decode<T: Decodable>(_ type: T.Type, _ row: [String: Any]) throws -> T {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(type, from: JSONSerialization.data(withJSONObject: row))
    }

    private func row(_ raw: [String: Any], candidate: Bool, detail: Bool, permission: Int) throws -> CoreMemoryRow {
        var keys: Set<String> = [
            "id", "version", "permission_version", "status", "memory_type", "topic", "subject_actor_id", "content",
        ]
        keys.insert(candidate ? "blocks" : "assisted")
        if detail { keys.insert("conflicts") }
        try CoreHistoryWire.keys(raw, keys)
        let row = try decode(CoreMemoryRow.self, raw)
        guard CoreManagementCommand.identifier(row.id), row.version > 0, row.permissionVersion > 0,
            row.subjectActorId.map(CoreManagementCommand.identifier) ?? candidate,
            row.topic.unicodeScalars.count <= 256, (row.content?.unicodeScalars.count ?? 0) <= 4000,
            row.status == (candidate ? "pending" : "active"),
            candidate == row.candidate, candidate || row.content != nil && row.permissionVersion == permission,
            row.content == nil || (row.blocks ?? []).isEmpty && row.permissionVersion == permission,
            !detail || row.conflicts != nil && (row.conflicts?.count ?? 0) <= 22
        else { throw CorePreviewError.invalidResponse }
        for c in row.conflicts ?? [] {
            if c.kind == "pending_disagreement" {
                guard c.candidateId.map(CoreManagementCommand.identifier) == true, c.memoryId == nil,
                    c.version == nil
                else { throw CorePreviewError.invalidResponse }
            } else {
                guard ["different_value", "inference_vs_fact"].contains(c.kind),
                    c.memoryId.map(CoreManagementCommand.identifier) == true,
                    c.candidateId == nil, (c.version ?? 0) > 0
                else { throw CorePreviewError.invalidResponse }
            }
        }
        return row
    }

    private func page<T: Identifiable & Sendable>(
        _ route: String, _ scope: CorePreviewScope, _ permission: Int,
        _ fields: [String: Any], _ cursor: CoreMemoryCursor?,
        project: ([String: Any]) throws -> T
    ) async throws -> CoreMemoryPage<T> {
        let parameters = try JSONSerialization.data(withJSONObject: fields, options: [.sortedKeys])
        var body = fields
        if let cursor {
            guard cursor.route == route, cursor.scope == scope, cursor.parameters == parameters,
                cursor.permission == permission
            else { throw CorePreviewError.invalidResponse }
            body["cursor"] = try CoreHistoryWire.object(cursor.raw)
        } else {
            body["cursor"] = NSNull()
        }
        let root = try await request(route, scope, permission, body, ["items", "next_cursor"])
        guard let rows = root["items"] as? [[String: Any]], rows.count <= 10 else {
            throw CorePreviewError.invalidResponse
        }
        let items = try rows.map(project)
        guard Set(items.map(\.id)).count == items.count else { throw CorePreviewError.invalidResponse }
        var next: CoreMemoryCursor?
        if !(root["next_cursor"] is NSNull) {
            guard let raw = root["next_cursor"] as? [String: Any], items.count == 10,
                let binding = raw["binding"] as? String,
                binding.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil
            else { throw CorePreviewError.invalidResponse }
            try CoreHistoryWire.keys(raw, ["binding", "after"])
            let data = try JSONSerialization.data(withJSONObject: raw, options: [.sortedKeys])
            guard data != cursor?.raw else { throw CorePreviewError.invalidResponse }
            next = .init(scope: scope, permission: permission, route: route, parameters: parameters, raw: data)
        }
        return .init(items: items, next: next)
    }

    public func candidates(_ scope: CorePreviewScope, _ permission: Int, after: CoreMemoryCursor? = nil)
        async throws -> CoreMemoryPage<CoreMemoryRow>
    {
        try await page("candidates", scope, permission, [:], after) {
            try row($0, candidate: true, detail: false, permission: permission)
        }
    }

    public func search(
        _ scope: CorePreviewScope, _ permission: Int, query: CoreMemoryQuery, after: CoreMemoryCursor? = nil
    ) async throws -> CoreMemoryPage<CoreMemoryRow> {
        guard query.keyword.unicodeScalars.count <= 80, query.subject.map(CoreManagementCommand.identifier) ?? true
        else { throw CorePreviewError.invalidResponse }
        return try await page("search", scope, permission, ["query": query.fields], after) {
            let item = try row($0, candidate: false, detail: false, permission: permission)
            guard query.type.map({ $0 == item.memoryType }) ?? true,
                query.subject.map({ $0 == item.subjectActorId }) ?? true
            else { throw CorePreviewError.invalidResponse }
            return item
        }
    }

    public func inspect(_ scope: CorePreviewScope, _ permission: Int, id: String) async throws -> CoreMemoryRow {
        let root = try await request("inspect", scope, permission, ["candidate_id": id], ["candidate"])
        guard let raw = root["candidate"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        let item = try row(raw, candidate: true, detail: true, permission: permission)
        guard item.id == id else { throw CorePreviewError.invalidResponse }
        return item
    }

    public func evidence(
        _ scope: CorePreviewScope, _ permission: Int, target: CoreMemoryRow,
        after: CoreMemoryCursor? = nil
    ) async throws -> CoreMemoryPage<CoreMemorySource> {
        let fields: [String: Any] = [
            "target_kind": target.candidate ? "candidate" : "memory", "target_id": target.id,
            "version": target.version,
            "subject_actor_id": target.candidate ? NSNull() as Any : target.subjectActorId as Any,
        ]
        return try await page("evidence", scope, permission, fields, after) { raw in
            var keys: Set<String> = [
                "evidence_id", "source_event_id", "conversation_id", "turn_id", "message_id", "actor_id",
                "history_seq", "source_kind", "permission_version",
            ]
            if raw["quote"] != nil { keys.insert("quote") }
            try CoreHistoryWire.keys(raw, keys)
            let source = try decode(CoreMemorySource.self, raw)
            guard
                [
                    source.id, source.sourceEventId, source.conversationId, source.turnId, source.messageId,
                    source.actorId,
                ].allSatisfy(CoreManagementCommand.identifier),
                source.historySeq > 0, source.permissionVersion == permission,
                ["user", "assistant"].contains(source.sourceKind),
                (source.quote?.unicodeScalars.count ?? 0) <= 4000
            else { throw CorePreviewError.invalidResponse }
            return source
        }
    }

    public func review(_ scope: CorePreviewScope, _ command: CoreMemoryCommand) async throws {
        _ = try await reconcile(scope, command, historical: false)
    }

    public func outcome(_ scope: CorePreviewScope, _ command: CoreMemoryCommand) async throws -> CoreMemoryOutcome {
        try await reconcile(scope, command, historical: true)
    }

    private func reconcile(_ scope: CorePreviewScope, _ cmd: CoreMemoryCommand, historical: Bool) async throws
        -> CoreMemoryOutcome
    {
        guard historical ? cmd.scope.sameAuthority(as: scope) : cmd.scope == scope else {
            throw CorePreviewError.invalidResponse
        }
        let fields: Set<String> = ["request_key", historical ? "outcome" : "receipt"]
        let root = try await request(
            historical ? "review-outcome" : "review", scope, cmd.permission, cmd.fields, fields,
            optionalReceipt: historical)
        guard root["request_key"] as? String == cmd.key else { throw CorePreviewError.invalidResponse }
        if historical {
            guard let word = root["outcome"] as? String, let outcome = CoreMemoryOutcome(rawValue: word) else {
                throw CorePreviewError.invalidResponse
            }
            if outcome != .committed { return outcome }
        }
        let memory = [.correct, .forget].contains(cmd.action)
        let accepted = [.accept, .update].contains(cmd.action)
        let identity = memory ? "memory_id" : "candidate_id"
        var keys: Set<String> = ["version", "status", historical ? "action" : identity]
        if accepted {
            keys.insert("memory_version")
            if !historical { keys.insert("memory_id") }
        }
        guard let receipt = root["receipt"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        try CoreHistoryWire.keys(receipt, keys)
        guard receipt["status"] as? String == cmd.action.status,
            try CoreHistoryWire.integer(receipt["version"], minimum: 1) == cmd.version
                + (cmd.action == .forget ? 0 : 1),
            historical
                ? receipt["action"] as? String == cmd.action.rawValue : receipt[identity] as? String == cmd.target
        else { throw CorePreviewError.invalidResponse }
        if accepted {
            _ = try CoreHistoryWire.integer(receipt["memory_version"], minimum: 1)
            if !historical { _ = try CoreHistoryWire.identifier(receipt["memory_id"]) }
        }
        return .committed
    }
}
