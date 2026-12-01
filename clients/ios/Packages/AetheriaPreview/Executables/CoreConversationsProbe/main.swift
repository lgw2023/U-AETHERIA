import AetheriaPreview
import Foundation
#if canImport(Glibc)
import Glibc
#else
import Darwin
#endif

/// Actual bounded URLSession transports only. Python owns two independent Core
/// profiles and joins these actual observations to each profile's SQLite.
@main
struct CoreConversationsProbe {
    struct Failure: Error, CustomStringConvertible {
        let description: String
        init(_ message: String) { description = message }
    }

    @MainActor static func require(_ condition: @autoclosure () -> Bool, _ message: String) throws {
        if !condition() { throw Failure(message) }
    }

    @MainActor static func wait(_ label: String, until condition: () -> Bool) async throws {
        let deadline = Date().addingTimeInterval(12)
        while !condition() {
            if Date() >= deadline { throw Failure("Timed out: " + label) }
            try await Task.sleep(nanoseconds: 25_000_000)
        }
    }

    static func object<T: Encodable>(_ value: T) throws -> [String: Any] {
        guard let result = try JSONSerialization.jsonObject(with: JSONEncoder().encode(value)) as? [String: Any]
        else { throw Failure("Actual response was not a JSON object") }
        return result
    }

    static func scopeRecord(_ scope: CorePreviewScope) -> [String: Any] {
        ["bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
         "owner_id": scope.ownerID, "character_id": scope.characterID, "conversation_id": scope.conversationID]
    }

    @MainActor static func sessionRecord(_ name: String, _ client: CorePreviewClient) throws -> [String: Any] {
        guard let scope = client.state.scope, client.state.connection == .online else { throw Failure("No actual selected session") }
        return scopeRecord(scope).merging(["scenario": name, "display_name": client.state.displayName]) { _, value in value }
    }

    @MainActor static func operationRecord(_ name: String, _ client: CorePreviewClient) throws -> [String: Any] {
        guard let scope = client.state.scope, let operation = client.state.operationID, let turn = client.state.turnID
        else { throw Failure("Missing actual scoped operation identity") }
        try require(client.state.submissionCount == 1, "Selection work repeated an explicit submission")
        return scopeRecord(scope).merging(["scenario": name, "operation": operation, "turn_id": turn,
            "submission_count": client.state.submissionCount, "submitted_text": client.state.submittedText,
            "response": client.state.committedText as Any? ?? NSNull(), "phase": client.state.phase.rawValue]) { _, value in value }
    }

    @MainActor static func directoryRecord(_ name: String, _ client: CoreConversationsClient) throws -> [String: Any] {
        guard let scope = client.state.scope, let page = client.state.page else { throw Failure("Missing actual directory page") }
        var value = try object(page)
        value.removeValue(forKey: "next_cursor")
        return scopeRecord(scope).merging(["scenario": name, "conversations": value,
            "has_next": page.nextCursor != nil, "after": page.nextCursor?.after as Any? ?? NSNull(),
            "request_count": client.state.requestCount, "applied_lease": client.state.lastAppliedLease]) { _, value in value }
    }

    @MainActor static func directory(_ client: CoreConversationsClient) async throws -> ([[String: Any]], CoreConversationsCursor) {
        try require(client.loadFirst(), "First directory request unavailable")
        try await wait("first directory page") { !client.state.isLoading }
        guard let first = client.state.page, let cursor = first.nextCursor else { throw Failure("Missing real directory continuation") }
        try require(first.items.count == 16 && client.state.error == nil, "First directory page did not contain sixteen records")
        var pages = [try directoryRecord("initial-0", client)]
        try require(client.loadNext(), "Directory continuation unavailable")
        try await wait("second directory page") { !client.state.isLoading }
        guard let last = client.state.page else { throw Failure("Missing second directory page") }
        try require(last.items.count == 2 && last.nextCursor == nil && client.state.error == nil, "Directory did not terminate as 16/2")
        try require(Set(first.items.map(\.conversationID)).isDisjoint(with: last.items.map(\.conversationID)), "Directory repeated a conversation")
        pages.append(try directoryRecord("initial-1", client))
        return (pages, cursor)
    }

    @MainActor static func readers(_ name: String, configuration: CorePreviewConfiguration,
                                   scope: CorePreviewScope) async throws -> ([String: Any], [String: Any]) {
        let history = try await CoreHistoryTransport(configuration: configuration).page(scope: scope, cursor: nil)
        var page = try object(history.page)
        page.removeValue(forKey: "older"); page.removeValue(forKey: "newer")
        page["has_older"] = history.page.older != nil
        page["has_newer"] = history.page.newer != nil
        page.merge(scopeRecord(history.scope)) { _, value in value }
        page["scenario"] = name
        try require(!history.page.items.isEmpty && history.page.conversationID == scope.conversationID,
                    "Selected history omitted its actual scoped seed")
        let search = CoreHistorySearchClient(configuration: configuration)
        defer { search.retire() }
        search.bind(scope: scope, active: true, online: true)
        try require(search.search(query: "ios07", speaker: .user), "Selected search unavailable")
        try await wait("selected search") { !search.state.isLoading }
        guard let results = search.state.results, search.state.error == nil else { throw Failure("Selected search failed") }
        try require(!results.items.isEmpty && results.items.allSatisfy { $0.conversationID == scope.conversationID },
                    "Selected search mixed conversation identities")
        var searchValue = try object(results)
        searchValue.removeValue(forKey: "next_cursor")
        searchValue["next_position"] = results.nextCursor.map { ["as_of": $0.asOf, "upper": $0.upper, "offset": $0.offset] } as Any? ?? NSNull()
        searchValue["items"] = try results.items.map { item -> [String: Any] in
            var value = try object(item); value.removeValue(forKey: "target"); return value
        }
        let record = scopeRecord(scope).merging(["scenario": name, "query": search.state.query,
            "speaker": search.state.speaker.rawValue, "request_count": search.state.requestCount,
            "applied_lease": search.state.lastAppliedSearchLease, "search": searchValue]) { _, value in value }
        return (page, record)
    }

    @MainActor static func rejected(_ name: String, status: Int, code: String,
                                    action: () async throws -> Void) async throws -> [String: Any] {
        do { try await action(); throw Failure("Unexpected HTTP success: " + name) }
        catch let error as CorePreviewError {
            guard case .server(let actualStatus, let actualCode) = error,
                  actualStatus == status, actualCode == code else { throw Failure("Wrong HTTP rejection: " + name) }
            return ["scenario": name, "status": status, "code": code]
        }
    }

    @MainActor static func normal(configuration: CorePreviewConfiguration, fixture: [String: Any]) async throws -> [String: Any] {
        guard let aID = fixture["conversation_a_id"] as? String, let bID = fixture["conversation_b_id"] as? String,
              let archivedID = fixture["archived_id"] as? String,
              let foreignCharacter = fixture["foreign_character_id"] as? String,
              let foreignID = fixture["foreign_conversation_id"] as? String else { throw Failure("Missing owned fixture identities") }
        let a = CorePreviewClient(configuration: configuration)
        let catalog = CoreConversationsClient(configuration: configuration)
        defer { a.retire(); catalog.retire() }
        a.connect()
        try await wait("default A handshake") { a.state.connection == .online }
        guard let aScope = a.state.scope else { throw Failure("Missing A scope") }
        try require(aScope.conversationID == aID && a.state.canSelectConversation, "Default session or selection eligibility changed")
        var sessions = [try sessionRecord("initial-a", a)]
        catalog.bind(scope: aScope, active: true, online: true)
        let (pages, cursor) = try await directory(catalog)
        try require(a.state.submissionCount == 0, "Directory browsing submitted a message")
        try require(a.send(text: "ios07 network explicit A"), "Explicit A send unavailable")
        try require(!a.state.canSelectConversation, "Submission did not block selection")
        try await wait("A completed") { a.state.phase == .completed }
        try require(a.state.committedText == "mock reply" && a.state.canSelectConversation, "A did not settle authoritatively")
        let aOperation = try operationRecord("selection-a", a)
        let aReaders = try await readers("selected-a", configuration: configuration, scope: aScope)
        let b = CorePreviewClient(configuration: configuration, transport: CorePreviewTransport(configuration: configuration,
            conversation: CoreConversationTarget(scope: aScope, conversationID: bID)))
        defer { b.retire() }
        b.connect()
        try await wait("explicit B handshake") { b.state.connection == .online }
        guard let bScope = b.state.scope else { throw Failure("Missing selected B scope") }
        try require(bScope.conversationID == bID && bScope.ownerID == aScope.ownerID && bScope.characterID == aScope.characterID,
                    "Candidate handshake selected another authority")
        sessions.append(try sessionRecord("selected-b", b))
        try require(b.send(text: "ios07 network explicit B"), "Explicit B send unavailable")
        try await wait("B completed") { b.state.phase == .completed }
        let bOperation = try operationRecord("selection-b", b)
        let bReaders = try await readers("selected-b", configuration: configuration, scope: bScope)
        let originalOperation = b.state.operationID
        b.disconnect()
        try require(!b.state.canSelectConversation, "Offline binding allowed a selection")
        b.reconnect()
        try await wait("selected B reconnect") { b.state.connection == .online && b.state.phase == .completed }
        try require(b.state.scope == bScope && b.state.operationID == originalOperation, "Reconnect fell back to default A or replaced B operation")
        sessions.append(try sessionRecord("reconnected-b", b))
        b.setActive(false); b.setActive(true); b.reconcile()
        try await wait("selected B foreground reconciliation") { b.state.phase == .completed }
        try require(b.state.scope == bScope && b.state.operationID == originalOperation, "Foreground reconciliation lost selected B")
        sessions.append(try sessionRecord("home-b", b))
        let returned = CorePreviewClient(configuration: configuration, transport: CorePreviewTransport(configuration: configuration,
            conversation: CoreConversationTarget(scope: bScope, conversationID: aID)))
        defer { returned.retire() }
        returned.connect()
        try await wait("explicit return A") { returned.state.connection == .online }
        try require(returned.state.scope == aScope && returned.state.submissionCount == 0, "Return A submitted or crossed authority")
        sessions.append(try sessionRecord("returned-a", returned))

        let transport = CoreConversationsTransport(configuration: configuration)
        let wrong = CorePreviewScope(bridgeID: aScope.bridgeID, coreGeneration: aScope.coreGeneration,
            ownerID: aScope.ownerID, characterID: foreignCharacter, conversationID: foreignID)
        let stale = CorePreviewScope(bridgeID: aScope.bridgeID, coreGeneration: "ios07-retired-generation",
            ownerID: aScope.ownerID, characterID: aScope.characterID, conversationID: aScope.conversationID)
        var tampered = try object(cursor)
        tampered["permission_version"] = cursor.permissionVersion + 1
        let staleCursor = try CoreConversationsCursor(opaqueJSON: JSONSerialization.data(withJSONObject: tampered))
        var negatives = [[String: Any]]()
        negatives.append(try await rejected("wrong-character", status: 403, code: "scope_mismatch") {
            _ = try await transport.page(scope: wrong, cursor: nil)
        })
        negatives.append(try await rejected("stale-generation", status: 409, code: "stale_core") {
            _ = try await transport.page(scope: stale, cursor: nil)
        })
        negatives.append(try await rejected("permission-cursor", status: 409, code: "invalid_cursor") {
            _ = try await transport.page(scope: aScope, cursor: staleCursor)
        })
        negatives.append(try await rejected("archived-session", status: 409, code: "archived") {
            _ = try await CorePreviewTransport(configuration: configuration,
                conversation: CoreConversationTarget(scope: aScope, conversationID: archivedID)).session()
        })
        negatives.append(try await rejected("foreign-session", status: 403, code: "scope_mismatch") {
            _ = try await CorePreviewTransport(configuration: configuration,
                conversation: CoreConversationTarget(scope: wrong, conversationID: foreignID)).session()
        })
        return ["directory": pages, "sessions": sessions, "operations": [aOperation, bOperation],
                "history_pages": [aReaders.0, bReaders.0], "searches": [aReaders.1, bReaders.1],
                "negative_requests": negatives, "reconnected_operation": originalOperation as Any? ?? NSNull()]
    }

    @MainActor static func dropped(configuration: CorePreviewConfiguration, fixture: [String: Any]) async throws -> [String: Any] {
        guard let aID = fixture["conversation_a_id"] as? String, let bID = fixture["conversation_b_id"] as? String
        else { throw Failure("Missing owned recovery identities") }
        let client = CorePreviewClient(configuration: configuration)
        let catalog = CoreConversationsClient(configuration: configuration)
        defer { client.retire(); catalog.retire() }
        client.connect()
        try await wait("recovery A handshake") { client.state.connection == .online }
        guard let scope = client.state.scope else { throw Failure("Missing original recovery scope") }
        try require(scope.conversationID == aID, "Recovery fixture did not start on A")
        catalog.bind(scope: scope, active: true, online: true)
        let (pages, _) = try await directory(catalog)
        var sessions = [try sessionRecord("initial-a", client)]
        try require(client.send(text: "hold"), "Explicit recovery hold unavailable")
        try await wait("lost submit response") { client.state.phase == .unknown }
        let unknownBlocked = !client.state.canSelectConversation
        let operation = client.state.operationID
        try require(unknownBlocked && operation != nil, "Unknown receipt did not keep the original operation and block selection")
        client.reconcile()
        try await wait("actual hold recovered") { client.state.phase == .streaming && client.state.partialText == "mock" }
        let activeBlocked = !client.state.canSelectConversation
        try require(activeBlocked && client.state.operationID == operation, "Active reconciliation allowed scope replacement")
        client.cancel()
        try await wait("original hold cancelled") { client.state.phase == .interrupted }
        let before = client.state.lastAppliedLease
        client.disconnect()
        let offlineBlocked = !client.state.canSelectConversation
        client.reconnect()
        try await wait("original cancelled operation reconnected") { client.state.phase == .interrupted && client.state.lastAppliedLease > before }
        let reconnected = client.state.lastAppliedLease
        client.setActive(false); client.setActive(true); client.reconcile()
        try await wait("original cancelled operation after foreground") { client.state.phase == .interrupted && client.state.lastAppliedLease > reconnected }
        let foreground = client.state.lastAppliedLease
        try require(client.state.operationID == operation && client.state.scope == scope && client.state.canSelectConversation,
                    "Recovery replaced operation/scope or terminal state did not release selection")
        let result = try operationRecord("active-cancelled", client)
        let candidate = CorePreviewClient(configuration: configuration, transport: CorePreviewTransport(configuration: configuration,
            conversation: CoreConversationTarget(scope: scope, conversationID: bID)))
        defer { candidate.retire() }
        candidate.connect()
        try await wait("post-cancellation B handshake") { candidate.state.connection == .online }
        try require(candidate.state.scope?.conversationID == bID && candidate.state.submissionCount == 0,
                    "Post-cancellation selection created a new operation")
        sessions.append(try sessionRecord("selected-b", candidate))
        return ["directory": pages, "sessions": sessions, "operations": [result],
                "blocked": ["unknown": unknownBlocked, "active": activeBlocked, "offline": offlineBlocked],
                "recovery_leases": ["before_reconnect": before, "after_reconnect": reconnected, "after_home": foreground],
                "original_operation": operation as Any? ?? NSNull()]
    }

    static func fixture(_ key: String) throws -> [String: Any] {
        guard let value = ProcessInfo.processInfo.environment[key], let data = Data(base64Encoded: value),
              let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { throw Failure("Run through clients/ios/scripts/conversation_network_checks.py") }
        return object
    }

    @MainActor static func main() async {
        do {
            let environment = ProcessInfo.processInfo.environment
            guard let normalValue = environment["AETHERIA_CORE_CONVERSATIONS_CONFIG_BASE64"],
                  let dropValue = environment["AETHERIA_CORE_CONVERSATIONS_DROP_CONFIG_BASE64"]
            else { throw Failure("Run through the owned conversation network runner") }
            let normalResult = try await normal(configuration: CorePreviewConfiguration(base64Encoded: normalValue),
                                          fixture: fixture("AETHERIA_CORE_CONVERSATIONS_FIXTURE_BASE64"))
            let droppedResult = try await dropped(configuration: CorePreviewConfiguration(base64Encoded: dropValue),
                                            fixture: fixture("AETHERIA_CORE_CONVERSATIONS_DROP_FIXTURE_BASE64"))
            let data = try JSONSerialization.data(withJSONObject: ["status": "passed", "normal": normalResult, "dropped": droppedResult], options: [.sortedKeys])
            print("IOS07_CONVERSATIONS_PROBE_RESULT " + String(decoding: data, as: UTF8.self))
        } catch {
            fputs(((error as? Failure)?.description ?? "Core conversations network probe failed") + "\n", stderr)
            exit(1)
        }
    }
}
