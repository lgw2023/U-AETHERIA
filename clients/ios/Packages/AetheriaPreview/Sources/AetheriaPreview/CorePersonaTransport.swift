import Foundation

#if canImport(FoundationNetworking)
    import FoundationNetworking
#endif

protocol CorePersonaTransporting: Sendable {
    func status(_ scope: CorePreviewScope) async throws -> PersonaStamp
    func document(_ scope: CorePreviewScope, _ stamp: PersonaStamp, version: Int?) async throws
        -> PersonaDocument
    func versions(_ scope: CorePreviewScope, _ stamp: PersonaStamp, after: PersonaCursor?)
        async throws -> PersonaPage<PersonaVersion>
    func candidates(_ scope: CorePreviewScope, _ stamp: PersonaStamp, after: PersonaCursor?)
        async throws -> PersonaPage<PersonaCandidate>
    func inspect(_ scope: CorePreviewScope, _ stamp: PersonaStamp, id: String) async throws
        -> PersonaCandidate
    func reconcile(_ scope: CorePreviewScope, _ command: PersonaCommand, historical: Bool)
        async throws -> PersonaOutcome
}

public struct CorePersonaTransport: CorePersonaTransporting {
    private let configuration: CorePreviewConfiguration
    private let observe: (@Sendable (Data) -> Void)?
    public init(configuration: CorePreviewConfiguration, observe: (@Sendable (Data) -> Void)? = nil) {
        self.configuration = configuration
        self.observe = observe
    }

    private func decode<T: Decodable>(_ object: Any?, as type: T.Type = T.self) throws -> T {
        guard let object, JSONSerialization.isValidJSONObject(object) else {
            throw CorePreviewError.invalidResponse
        }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(T.self, from: JSONSerialization.data(withJSONObject: object))
    }

    private func request(
        _ route: String, _ scope: CorePreviewScope, _ stamp: PersonaStamp?,
        _ fields: [String: Any], _ replyKeys: Set<String>
    ) async throws -> [String: Any] {
        guard scope.valid, scope.bridgeID == configuration.bridgeID else {
            throw CorePreviewError.invalidResponse
        }
        var body = fields
        body["bridge_id"] = scope.bridgeID
        body["core_generation"] = scope.coreGeneration
        body["character_id"] = scope.characterID
        body["conversation_id"] = scope.conversationID
        if let stamp {
            body["stamp"] = [
                "permission_version": stamp.permissionVersion, "anchor_version": stamp.anchorVersion,
                "persona_version": stamp.personaVersion, "control_revision": stamp.controlRevision,
                "memory_revision": stamp.memoryRevision,
            ]
        }
        var req = URLRequest(url: configuration.baseURL.appendingPathComponent("ios12/" + route))
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer " + configuration.token, forHTTPHeaderField: "Authorization")
        req.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        guard req.httpBody!.count <= 32768 else { throw CorePreviewError.invalidResponse }
        let (data, response) = try await CorePreviewBoundedRequest().run(
            req, makeConfiguration: { .ephemeral })
        let object = try CoreHistoryWire.object(data)
        guard response.statusCode == 200 else {
            guard let error = object["error"] as? [String: String], let code = error["code"],
                CorePreviewConfiguration.safeIdentifier(code)
            else { throw CorePreviewError.invalidResponse }
            throw CorePreviewError.server(status: response.statusCode, code: code)
        }
        var keys = replyKeys.union(["stamp"])
        if route == "control-outcome", object["outcome"] as? String == "committed" {
            keys.insert("receipt")
        }
        let root = try CoreManagementWire.envelope(data, scope: scope, fields: keys)
        guard let raw = root["stamp"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        try CoreHistoryWire.keys(
            raw,
            [
                "permission_version", "anchor_version", "persona_version", "control_revision",
                "memory_revision",
            ])
        for (key, value) in raw {
            _ = try CoreHistoryWire.integer(value, minimum: key.hasSuffix("revision") ? 0 : 1)
        }
        let actual: PersonaStamp = try decode(raw)
        guard actual.valid, stamp == nil || stamp == actual else {
            throw CorePreviewError.invalidResponse
        }
        if let observe {
            observe(
                try JSONSerialization.data(
                    withJSONObject: ["route": route, "body": body, "reply": root], options: [.sortedKeys]))
        }
        return root
    }

    public func status(_ scope: CorePreviewScope) async throws -> PersonaStamp {
        try await decode(request("status", scope, nil, [:], [])["stamp"])
    }

    public func document(_ scope: CorePreviewScope, _ stamp: PersonaStamp, version: Int? = nil)
        async throws -> PersonaDocument
    {
        let root = try await request(
            version == nil ? "current" : "version", scope, stamp,
            version.map { ["version": $0] } ?? [:], ["persona"])
        let doc: PersonaDocument = try decode(root["persona"])
        let fields = doc.fieldSchema
        guard doc.version > 0, doc.version == (version ?? stamp.personaVersion),
            doc.version <= stamp.personaVersion,
            !fields.isEmpty, fields.count <= 64, Set(fields.map(\.id)).count == fields.count,
            Set(doc.fields.keys) == Set(doc.fieldOrigins.keys),
            Set(doc.fields.keys).isSubset(of: Set(fields.filter(\.editable).map(\.id))),
            doc.fields.values.allSatisfy(\.valid),
            doc.fieldOrigins.values.allSatisfy({ (1...doc.version).contains($0) }),
            (version != nil) == (doc.fieldChanges != nil), (version != nil) == (doc.evidenceRefs != nil)
        else { throw CorePreviewError.invalidResponse }
        return doc
    }

    public func inspect(_ scope: CorePreviewScope, _ stamp: PersonaStamp, id: String) async throws
        -> PersonaCandidate
    {
        let root = try await request("inspect", scope, stamp, ["candidate_id": id], ["candidate"])
        let row: PersonaCandidate = try decode(root["candidate"])
        guard row.id == id, row.version > 0, let refs = row.evidenceRefs, refs.count <= 128,
            Set(refs.map(\.id)).count == refs.count
        else { throw CorePreviewError.invalidResponse }
        if row.evidenceState == "valid" {
            guard !refs.isEmpty, row.after?.valid == true, row.reason != nil,
                refs.allSatisfy({
                    row.extractor != "persona_reflection"
                        || ($0.modelCited != nil && $0.previewNumber != nil && $0.content != nil
                            && $0.quote != nil)
                })
            else { throw CorePreviewError.invalidResponse }
        } else {
            guard row.evidenceState == "invalid", refs.isEmpty, row.before == nil, row.after == nil,
                row.reason == nil
            else { throw CorePreviewError.invalidResponse }
        }
        return row
    }

    private func page<Row: Decodable & Sendable>(
        _ route: String, _ scope: CorePreviewScope, _ stamp: PersonaStamp,
        _ cursor: PersonaCursor?, id: (Row) -> String
    ) async throws -> PersonaPage<Row> {
        var rawCursor: Any = NSNull()
        let numeric = route == "versions"
        if let cursor {
            guard cursor.scope == scope, cursor.stamp == stamp, cursor.route == route else {
                throw CorePreviewError.invalidResponse
            }
            rawCursor = [
                "binding": cursor.binding,
                "after": numeric ? Int(cursor.position)! as Any : cursor.position,
            ]
        }
        let root = try await request(
            route, scope, stamp, ["cursor": rawCursor], ["items", "next_cursor"])
        let rows: [Row] = try decode(root["items"])
        guard rows.count <= 10 else { throw CorePreviewError.invalidResponse }
        func advances(_ new: String, _ old: String) -> Bool {
            numeric
                ? (Int(new) ?? -1) > (Int(old) ?? 0) : CoreManagementCommand.identifier(new) && new > old
        }
        var previous = cursor?.position ?? ""
        for row in rows {
            let position = id(row)
            guard advances(position, previous) else { throw CorePreviewError.invalidResponse }
            previous = position
        }
        var next: PersonaCursor?
        if !(root["next_cursor"] is NSNull) {
            guard let raw = root["next_cursor"] as? [String: Any],
                let binding = raw["binding"] as? String,
                binding.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil,
                cursor == nil || binding == cursor?.binding
            else { throw CorePreviewError.invalidResponse }
            try CoreHistoryWire.keys(raw, ["binding", "after"])
            let after =
                numeric
                ? String(try CoreHistoryWire.integer(raw["after"], minimum: 1))
                : try CoreHistoryWire.identifier(raw["after"])
            guard advances(after, cursor?.position ?? ""), after == previous || advances(after, previous),
                !numeric || rows.count == 10 && after == previous
            else { throw CorePreviewError.invalidResponse }
            next = PersonaCursor(
                scope: scope, stamp: stamp, route: route, binding: binding, position: after)
        }
        return PersonaPage(items: rows, next: next)
    }

    public func versions(
        _ scope: CorePreviewScope, _ stamp: PersonaStamp, after: PersonaCursor? = nil
    ) async throws -> PersonaPage<PersonaVersion> {
        try await page("versions", scope, stamp, after) { String($0.version) }
    }

    public func candidates(
        _ scope: CorePreviewScope, _ stamp: PersonaStamp, after: PersonaCursor? = nil
    ) async throws -> PersonaPage<PersonaCandidate> {
        try await page("candidates", scope, stamp, after) { $0.id }
    }

    func reconcile(_ scope: CorePreviewScope, _ command: PersonaCommand, historical: Bool)
        async throws -> PersonaOutcome
    {
        guard historical ? scope.sameAuthority(as: command.scope) : scope == command.scope else {
            throw CorePreviewError.invalidResponse
        }
        let stamp = command.stamp
        let root = try await request(
            historical ? "control-outcome" : "control", scope, stamp,
            ["request_key": command.key, "change": command.change.fields(version: stamp.personaVersion)],
            ["request_key", historical ? "outcome" : "receipt"])
        guard root["request_key"] as? String == command.key else {
            throw CorePreviewError.invalidResponse
        }
        if historical {
            guard let word = root["outcome"] as? String, let outcome = PersonaOutcome(rawValue: word)
            else { throw CorePreviewError.invalidResponse }
            if outcome != .committed { return outcome }
        }
        let receipt: PersonaReceipt = try decode(root["receipt"])
        let action = command.change.action
        guard let raw = root["receipt"] as? [String: Any] else {
            throw CorePreviewError.invalidResponse
        }
        var keys: Set<String> = ["version", "action", "control_revision"]
        if let candidate = command.change.candidateVersion {
            keys.formUnion(["candidate_version", "status"])
            guard candidate < Int.max, receipt.candidateVersion == candidate + 1,
                receipt.status
                    == ["accept": "accepted", "reject": "rejected", "edit_candidate": "pending"][action]
            else { throw CorePreviewError.invalidResponse }
        }
        try CoreHistoryWire.keys(raw, keys)
        guard receipt.action == action, receipt.controlRevision > stamp.controlRevision,
            receipt.version == stamp.personaVersion
                + (["edit", "rollback", "accept"].contains(action) ? 1 : 0)
        else { throw CorePreviewError.invalidResponse }
        return .committed
    }
}
