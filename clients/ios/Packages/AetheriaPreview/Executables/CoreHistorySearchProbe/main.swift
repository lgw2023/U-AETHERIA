import AetheriaPreview
import Foundation
#if canImport(Glibc)
import Glibc
#else
import Darwin
#endif

/// Only real bounded URLSession transports are used here. Python owns the
/// independent Host/Core and compares these observations with read-only SQLite.
@main
struct CoreHistorySearchProbe {
    struct Failure: Error, CustomStringConvertible {
        let description: String
        init(_ message: String) { description = message }
    }

    @MainActor
    static func require(_ condition: @autoclosure () -> Bool, _ label: String) throws {
        if !condition() { throw Failure(label) }
    }

    @MainActor
    static func wait(_ label: String, until condition: () -> Bool) async throws {
        let deadline = Date().addingTimeInterval(12)
        while !condition() {
            if Date() >= deadline { throw Failure("Timed out: " + label) }
            try await Task.sleep(nanoseconds: 25_000_000)
        }
    }

    static func object<T: Encodable>(_ value: T) throws -> [String: Any] {
        guard let result = try JSONSerialization.jsonObject(with: JSONEncoder().encode(value)) as? [String: Any] else {
            throw Failure("Actual response was not an object")
        }
        return result
    }

    @MainActor
    static func common(_ name: String, _ client: CoreHistorySearchClient, locating: Bool) throws -> [String: Any] {
        guard let scope = client.state.scope else { throw Failure("Missing actual search scope") }
        return ["scenario": name, "owner_id": scope.ownerID, "character_id": scope.characterID,
                "conversation_id": scope.conversationID, "bridge_id": scope.bridgeID,
                "core_generation": scope.coreGeneration, "query": client.state.query,
                "speaker": client.state.speaker.rawValue, "request_count": client.state.requestCount,
                "applied_lease": locating ? client.state.lastAppliedLocateLease : client.state.lastAppliedSearchLease]
    }

    @MainActor
    static func searchRecord(_ name: String, _ client: CoreHistorySearchClient) throws -> [String: Any] {
        guard let page = client.state.results else { throw Failure("Missing actual search response") }
        var record = try common(name, client, locating: false)
        var value = try object(page)
        value.removeValue(forKey: "next_cursor")
        value["items"] = try page.items.map { item -> [String: Any] in
            var result = try object(item)
            result.removeValue(forKey: "target")
            return result
        }
        if let cursor = page.nextCursor {
            value["next_position"] = ["as_of": cursor.asOf, "upper": cursor.upper, "offset": cursor.offset]
        } else { value["next_position"] = NSNull() }
        record["search"] = value
        return record
    }

    @MainActor
    static func locationRecord(_ name: String, _ client: CoreHistorySearchClient) throws -> [String: Any] {
        guard let location = client.state.location, let selected = client.state.selectedMessageID else {
            throw Failure("Missing actual original-message location")
        }
        var record = try common(name, client, locating: true)
        var page = try object(location.page)
        page.removeValue(forKey: "older")
        page.removeValue(forKey: "newer")
        page["has_older"] = location.page.older != nil
        page["has_newer"] = location.page.newer != nil
        record["selected_message_id"] = selected
        record["location"] = ["state": location.state, "character_state": location.characterState, "page": page]
        return record
    }

    @MainActor
    static func operation(_ name: String, _ client: CorePreviewClient) throws -> [String: Any] {
        guard let operation = client.state.operationID, let turn = client.state.turnID,
              let generation = client.state.coreGeneration else { throw Failure("Missing actual operation identity") }
        try require(client.state.submissionCount == 1, "Search work repeated an explicit submission")
        return ["scenario": name, "operation": operation, "turn_id": turn,
                "core_generation": generation, "submission_count": client.state.submissionCount,
                "submitted_text": client.state.submittedText,
                "response": client.state.committedText as Any? ?? NSNull(), "phase": client.state.phase.rawValue]
    }

    @MainActor
    static func loadSearch(_ label: String, _ client: CoreHistorySearchClient, action: () -> Bool) async throws {
        let lease = client.state.lastAppliedSearchLease
        try require(action(), "Search action was unavailable: " + label)
        try await wait(label) { !client.state.isLoading && (client.state.lastAppliedSearchLease > lease || client.state.error != nil) }
        try require(client.state.error == nil && client.state.results != nil, "Search response failed: " + label)
    }

    @MainActor
    static func loadLocation(_ label: String, _ client: CoreHistorySearchClient, action: () -> Bool) async throws {
        let lease = client.state.lastAppliedLocateLease
        try require(action(), "Original-message action was unavailable: " + label)
        try await wait(label) { !client.state.isLoading && (client.state.lastAppliedLocateLease > lease || client.state.error != nil) }
        try require(client.state.error == nil && client.state.location != nil, "Original-message response failed: " + label)
    }

    @MainActor
    static func traverse(_ scenario: String, query: String, speaker: CoreHistorySearchSpeaker,
                         client: CoreHistorySearchClient) async throws -> [String: Any] {
        try await loadSearch("first " + scenario, client) { client.search(query: query, speaker: speaker) }
        guard let initial = client.state.results else { throw Failure("Missing first search batch") }
        var records = [try searchRecord("batch-0", client)]
        var seen = Set(initial.items.map(\.messageID))
        var index = 0
        if scenario == "empty-continue" {
            try require(initial.items.isEmpty && initial.nextCursor != nil, "Sparse search did not expose empty continuation")
        }
        while client.state.canContinue {
            index += 1
            try require(index < 20, "Search continuation did not terminate")
            try await loadSearch("continue " + scenario, client) { client.continueSearch() }
            guard let next = client.state.results else { throw Failure("Missing continued search batch") }
            try require(next.asOf == initial.asOf, "Search continuation changed snapshot")
            try require(seen.isDisjoint(with: next.items.map(\.messageID)), "Search continuation repeated an identity")
            seen.formUnion(next.items.map(\.messageID))
            records.append(try searchRecord("batch-\(index)", client))
        }
        if scenario == "empty-continue" { try require(!seen.isEmpty, "Sparse continuation did not find the oldest message") }
        if scenario == "wrong-case" { try require(seen.isEmpty, "Literal search unexpectedly folded case") }
        if ["all", "user", "assistant", "literal"].contains(scenario) {
            try require(records.count > 1 && !seen.isEmpty, "Fixture did not exercise complete multipage search")
        }
        return ["scenario": scenario, "records": records]
    }

    @MainActor
    static func resultState(_ client: CoreHistorySearchClient) throws -> [String: Any] {
        guard let results = client.state.results, let selected = client.state.selectedMessageID else {
            throw Failure("Missing retained result identity")
        }
        return ["query": client.state.query, "speaker": client.state.speaker.rawValue,
                "message_ids": results.items.map(\.messageID), "selected_message_id": selected,
                "request_count": client.state.requestCount]
    }

    static func tampered(_ data: Data) throws -> Data {
        guard var value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw Failure("Issued opaque token was not an object")
        }
        value["signature"] = String(repeating: "0", count: 64)
        return try JSONSerialization.data(withJSONObject: value)
    }

    @MainActor
    static func rejected(_ label: String, status: Int, code: String,
                         action: () async throws -> Void) async throws -> [String: Any] {
        do { try await action() }
        catch let error as CorePreviewError {
            if case .server(let actualStatus, let actualCode) = error,
               actualStatus == status, actualCode == code {
                return ["scenario": label, "status": actualStatus, "code": actualCode]
            }
            throw Failure("Unexpected actual HTTP rejection: " + label)
        }
        throw Failure("Invalid search request succeeded: " + label)
    }

    @MainActor
    static func run(_ configuration: CorePreviewConfiguration) async throws -> [String: Any] {
        let completion = CorePreviewClient(configuration: configuration)
        let client = CoreHistorySearchClient(configuration: configuration)
        defer { completion.retire(); client.retire() }
        completion.connect()
        try await wait("Core handshake") { completion.state.connection == .online }
        guard let scope = completion.state.scope else { throw Failure("Missing authenticated Core scope") }
        client.bind(scope: scope, active: true, online: true)
        var traversals = [[String: Any]]()
        for (name, query, speaker) in [
            ("all", "ios06", CoreHistorySearchSpeaker.all), ("user", "ios06", .user),
            ("assistant", "mock reply", .assistant), ("literal", "literal%_\\🙂 e\u{301}", .all),
            ("empty-continue", "ios06 oldest", .all), ("wrong-case", "IOS06", .all)
        ] {
            traversals.append(try await traverse(name, query: query, speaker: speaker, client: client))
        }
        try require(completion.state.submissionCount == 0, "Reading submitted a conversation operation")

        try await loadSearch("selection first batch", client) { client.search(query: "ios06", speaker: .user) }
        guard let originalCursor = client.state.results?.nextCursor else { throw Failure("Missing issued search cursor") }
        try await loadSearch("selection second batch", client) { client.continueSearch() }
        guard let selectedResults = client.state.results, selectedResults.items.count > 12 else {
            throw Failure("Second batch lacks a useful original-context target")
        }
        let selectedItem = selectedResults.items[12]
        var searches = [try searchRecord("selected-results", client)]
        try await loadLocation("select original", client) { client.locate(selectedItem) }
        client.backToResults()
        let before = try resultState(client)
        try await loadLocation("reopen selected original", client) { client.locate(selectedItem) }
        guard let originalLocation = client.state.location, let originalHistoryCursor = originalLocation.page.older else {
            throw Failure("Original context did not expose an older page")
        }
        var locations = [try locationRecord("selected", client)]
        try await loadLocation("older original context", client) { client.loadOlderContext() }
        locations.append(try locationRecord("older-context", client))
        try await loadLocation("newer original context", client) { client.loadNewerContext() }
        locations.append(try locationRecord("newer-context", client))
        guard let frozenLocation = client.state.location else { throw Failure("Missing retained context") }
        let beforeBack = client.state.requestCount
        client.backToResults()
        let after = try resultState(client)
        try require(client.state.requestCount == beforeBack && client.state.results == selectedResults,
                    "Return to results issued another request or replaced the result segment")

        try require(completion.send(text: "ios06 network completed while reading selected search results"), "Explicit send failed")
        try await wait("new persistent reply") { completion.state.phase == .completed }
        try require(completion.state.committedText == "mock reply", "Missing actual completed reply")
        try require(client.state.results == selectedResults && client.state.location == frozenLocation,
                    "New operation replaced the fixed search or original-message snapshot")
        searches.append(try searchRecord("frozen-after-completed", client))
        locations.append(try locationRecord("frozen-after-completed", client))
        let completedRecord = try operation("search-completed", completion)
        try await loadSearch("explicit fresh search", client) { client.search(query: "ios06", speaker: .user) }
        searches.append(try searchRecord("refreshed-after-completed", client))
        try require(client.state.results?.items.contains { $0.operation == completion.state.operationID } == true,
                    "Explicit new snapshot did not include its durable operation")

        guard let recoveryItem = client.state.results?.items.first else { throw Failure("Missing recovery target") }
        try await loadLocation("selected recovery original", client) { client.locate(recoveryItem) }
        guard let retainedLocation = client.state.location else { throw Failure("Missing recovery location") }
        var recoveryLocations = [try locationRecord("selected", client)]
        let active = CorePreviewClient(configuration: configuration)
        defer { active.retire() }
        active.connect()
        try await wait("second handshake") { active.state.connection == .online }
        try require(active.send(text: "hold"), "Explicit hold failed")
        try await wait("actual active prefix") { active.state.phase == .streaming && active.state.partialText == "mock" }
        let activeOperation = active.state.operationID
        let activeTurn = active.state.turnID
        try await loadLocation("original while active", client) { client.reloadLocation() }
        recoveryLocations.append(try locationRecord("during-active", client))
        try require(client.state.location == retainedLocation && active.state.phase == .streaming
                    && active.state.operationID == activeOperation && active.state.turnID == activeTurn,
                    "Original-message read changed the active operation or its snapshot")
        active.cancel()
        try await wait("actual cancellation") { active.state.phase == .interrupted }
        try require(active.state.cancellationAccepted == true, "Core did not accept cancellation")
        let cancelledRecord = try operation("search-cancelled", active)

        let beforeReconnect = client.state.lastAppliedLocateLease
        let beforeReconnectCount = client.state.requestCount
        active.disconnect()
        client.bind(scope: scope, active: true, online: false)
        try require(!client.reloadLocation() && client.state.location == retainedLocation,
                    "Offline navigation issued a request or discarded seen original content")
        recoveryLocations.append(try locationRecord("offline", client))
        active.reconnect()
        try await wait("same cancelled operation reconnect") { active.state.connection == .online && active.state.phase == .interrupted }
        try require(active.state.operationID == activeOperation && active.state.turnID == activeTurn,
                    "Reconnect replaced the original operation")
        client.bind(scope: scope, active: true, online: true)
        try require(client.state.requestCount == beforeReconnectCount, "Reconnect automatically searched again")
        try await loadLocation("explicit original reload after reconnect", client) { client.reloadLocation() }
        recoveryLocations.append(try locationRecord("reconnected", client))
        let afterReconnect = client.state.lastAppliedLocateLease
        let beforeResumeCount = client.state.requestCount
        // The CLI exercises the same client lifecycle transitions. Native Home
        // and keyboard behavior are separately observed by the two UI tests.
        client.bind(scope: scope, active: false, online: true)
        client.bind(scope: scope, active: true, online: true)
        try require(client.state.requestCount == beforeResumeCount, "Resume automatically searched again")
        try await loadLocation("explicit original reload after resume", client) { client.reloadLocation() }
        recoveryLocations.append(try locationRecord("home", client))
        let afterHome = client.state.lastAppliedLocateLease
        try require(client.state.location == retainedLocation && beforeReconnect < afterReconnect && afterReconnect < afterHome,
                    "Recovery did not apply fresh responses to the same original snapshot")

        let transport = CoreHistorySearchTransport(configuration: configuration)
        let wrongScope = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: scope.coreGeneration,
                                          ownerID: scope.ownerID, characterID: "ios06-wrong-character", conversationID: scope.conversationID)
        let staleScope = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "ios06-retired-generation",
                                          ownerID: scope.ownerID, characterID: scope.characterID, conversationID: scope.conversationID)
        let forgedSearch = try CoreHistorySearchCursor(opaqueJSON: tampered(originalCursor.opaqueJSON))
        let forgedTarget = try CoreHistorySearchTarget(opaqueJSON: tampered(selectedItem.target.opaqueJSON))
        let forgedLocation = try CoreHistoryCursor(opaqueJSON: tampered(originalHistoryCursor.opaqueJSON))
        var negatives = [[String: Any]]()
        negatives.append(try await rejected("wrong-scope", status: 403, code: "scope_mismatch") {
            _ = try await transport.search(scope: wrongScope, query: "ios06", speaker: .user, cursor: nil)
        })
        negatives.append(try await rejected("stale-generation", status: 409, code: "stale_core") {
            _ = try await transport.search(scope: staleScope, query: "ios06", speaker: .user, cursor: nil)
        })
        negatives.append(try await rejected("tampered-search-cursor", status: 409, code: "invalid_cursor") {
            _ = try await transport.search(scope: scope, query: "ios06", speaker: .user, cursor: forgedSearch)
        })
        negatives.append(try await rejected("tampered-locate-target", status: 409, code: "invalid_cursor") {
            _ = try await transport.locate(scope: scope, target: forgedTarget, cursor: nil)
        })
        negatives.append(try await rejected("tampered-location-cursor", status: 409, code: "invalid_cursor") {
            _ = try await transport.locate(scope: scope, target: selectedItem.target, cursor: forgedLocation)
        })
        try require(completion.state.submissionCount == 1 && active.state.submissionCount == 1,
                    "Search/navigation changed operation admission counts")
        return ["status": "passed", "traversals": traversals, "searches": searches, "locations": locations,
                "operations": [completedRecord, cancelledRecord], "negative_requests": negatives,
                "return_state": ["before": before, "after": after, "before_back_request_count": beforeBack],
                "recovery": ["locations": recoveryLocations, "recovery_leases": ["before_reconnect": beforeReconnect,
                              "after_reconnect": afterReconnect, "after_home": afterHome]]]
    }

    @MainActor
    static func main() async {
        do {
            guard let value = ProcessInfo.processInfo.environment["AETHERIA_CORE_SEARCH_CONFIG_BASE64"] else {
                throw Failure("Run through clients/ios/scripts/search_network_checks.py")
            }
            let result = try await run(CorePreviewConfiguration(base64Encoded: value))
            let data = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
            print("IOS06_SEARCH_PROBE_RESULT " + String(decoding: data, as: UTF8.self))
        } catch {
            let message = (error as? Failure)?.description ?? "Core search network probe failed"
            fputs(message + "\n", stderr)
            exit(1)
        }
    }
}
