import AetheriaPreview
import Foundation
#if canImport(Glibc)
import Glibc
#else
import Darwin
#endif

/// Uses the actual bounded URLSession transports. Python owns an independent
/// Host/Core and verifies every observed page against its final SQLite audit.
@main
struct CoreHistoryProbe {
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

    @MainActor
    static func page(_ name: String, _ client: CoreHistoryClient) throws -> [String: Any] {
        guard let scope = client.state.scope, let page = client.state.page else {
            throw Failure("Missing actual history page")
        }
        guard var value = try JSONSerialization.jsonObject(with: JSONEncoder().encode(page)) as? [String: Any] else {
            throw Failure("History page did not encode as a receipt")
        }
        // Keep the Core fields and null/omission encoding exactly as received;
        // opaque signed cursors are deliberately excluded from public evidence.
        value.removeValue(forKey: "older")
        value.removeValue(forKey: "newer")
        value["scenario"] = name
        value["bridge_id"] = scope.bridgeID
        value["core_generation"] = scope.coreGeneration
        value["has_older"] = page.older != nil
        value["has_newer"] = page.newer != nil
        return value
    }

    @MainActor
    static func operation(_ name: String, _ client: CorePreviewClient) throws -> [String: Any] {
        guard let operation = client.state.operationID, let turn = client.state.turnID,
              let generation = client.state.coreGeneration else {
            throw Failure("Missing actual operation identity")
        }
        try require(client.state.submissionCount == 1, "History work repeated an explicit submit")
        return ["scenario": name, "operation": operation, "turn_id": turn,
                "core_generation": generation, "submission_count": client.state.submissionCount,
                "submitted_text": client.state.submittedText,
                "response": client.state.committedText as Any? ?? NSNull(),
                "phase": client.state.phase.rawValue]
    }

    @MainActor
    static func load(_ label: String, _ history: CoreHistoryClient, action: () -> Void) async throws {
        let lease = history.state.lastAppliedLease
        action()
        try await wait(label) { !history.state.isLoading && history.state.lastAppliedLease > lease }
        try require(history.state.error == nil && history.state.page != nil, "History page failed")
    }

    @MainActor
    static func rejected(_ label: String, status: Int, code: String,
                         action: () async throws -> Void) async throws -> [String: Any] {
        do {
            try await action()
        } catch let error as CorePreviewError {
            if case .server(let actualStatus, let actualCode) = error,
               actualStatus == status, actualCode == code {
                return ["scenario": label, "status": actualStatus, "code": actualCode]
            }
            throw Failure("Unexpected rejection: " + label)
        }
        throw Failure("Invalid history request succeeded: " + label)
    }

    @MainActor
    static func run(_ configuration: CorePreviewConfiguration) async throws -> [String: Any] {
        let completion = CorePreviewClient(configuration: configuration)
        let history = CoreHistoryClient(configuration: configuration)
        defer { completion.retire(); history.retire() }
        completion.connect()
        try await wait("Core handshake") { completion.state.connection == .online }
        guard let scope = completion.state.scope else { throw Failure("Missing Core scope") }
        history.bind(scope: scope, active: true, online: true)
        try await load("latest history", history) { _ = history.loadLatest() }
        guard let firstPage = history.state.page, let originalOlder = firstPage.older else {
            throw Failure("Seed fixture must require pagination")
        }
        let originalSnapshot = firstPage.asOf
        var pages: [[String: Any]] = [try page("initial-latest", history)]
        var pageIndex = 0
        while history.state.canLoadOlder {
            pageIndex += 1
            try require(pageIndex < 10, "History cursor did not terminate")
            try await load("older history", history) { _ = history.loadOlder() }
            try require(history.state.page?.asOf == originalSnapshot, "Older changed the fixed snapshot")
            pages.append(try page("initial-older-\(pageIndex)", history))
        }
        try require(pageIndex >= 2, "Fixture did not exercise more than two pages")
        try require(completion.state.submissionCount == 0, "Reading history submitted an operation")
        try await load("newer history", history) { _ = history.loadNewer() }
        guard let frozen = history.state.page else { throw Failure("Missing frozen page") }
        pages.append(try page("return-newer", history))

        try require(completion.send(text: "ios05 network completed while reading older history"), "Explicit completion send failed")
        try await wait("new persistent reply") { completion.state.phase == .completed }
        try require(completion.state.committedText == "mock reply", "Missing Core reply")
        history.checkForUpdates()
        try await wait("new history status") { !history.state.isCheckingForUpdates && history.state.hasNewMessages }
        try require(history.state.page == frozen, "Status update replaced the reading page")
        pages.append(try page("frozen-after-completed", history))
        let completedRecord = try operation("history-completed", completion)
        try await load("explicit return to latest", history) { _ = history.loadLatest() }
        try require((history.state.page?.asOf ?? 0) > originalSnapshot, "Explicit refresh did not include new history")
        try require(!history.state.hasNewMessages, "New snapshot still reports unread history")
        pages.append(try page("latest-after-completed", history))

        let active = CorePreviewClient(configuration: configuration)
        defer { active.retire() }
        active.connect()
        try await wait("second Core handshake") { active.state.connection == .online }
        try require(active.send(text: "hold"), "Explicit hold send failed")
        try await wait("actual in-flight prefix") { active.state.phase == .streaming && active.state.partialText == "mock" }
        let activeOperation = active.state.operationID
        let activeTurn = active.state.turnID
        try await load("history while Core generates", history) { _ = history.loadOlder() }
        guard let duringActive = history.state.page else { throw Failure("Missing in-flight history page") }
        pages.append(try page("older-during-active", history))
        try require(active.state.phase == .streaming && active.state.operationID == activeOperation,
                    "History cancelled or replaced active generation")
        history.bind(scope: scope, active: false, online: true)
        try require(history.state.page == duringActive, "Background discarded the reading page")
        history.bind(scope: scope, active: true, online: true)
        active.disconnect()
        active.reconnect()
        try await wait("original active operation reconnect") { active.state.connection == .online && active.state.phase == .streaming }
        try require(active.state.operationID == activeOperation && active.state.turnID == activeTurn,
                    "Reconnect replaced original generation")
        active.cancel()
        try await wait("Core cancel terminal") { active.state.phase == .interrupted }
        try require(active.state.cancellationAccepted == true, "Missing actual cancel acceptance")
        history.checkForUpdates()
        try await wait("history after cancellation") { !history.state.isCheckingForUpdates && history.state.hasNewMessages }
        try require(history.state.page == duringActive, "Cancellation moved the reading page")
        pages.append(try page("frozen-after-cancel", history))
        let cancelledRecord = try operation("history-cancelled", active)
        try await load("latest after cancellation", history) { _ = history.loadLatest() }
        pages.append(try page("latest-after-cancel", history))

        let transport = CoreHistoryTransport(configuration: configuration)
        let wrongScope = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: scope.coreGeneration,
                                          ownerID: scope.ownerID, characterID: "ios05-wrong-character",
                                          conversationID: scope.conversationID)
        let staleScope = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "ios05-retired-generation",
                                          ownerID: scope.ownerID, characterID: scope.characterID,
                                          conversationID: scope.conversationID)
        guard var forged = try JSONSerialization.jsonObject(with: originalOlder.opaqueJSON) as? [String: Any] else {
            throw Failure("Issued Core cursor was not an object")
        }
        forged["signature"] = String(repeating: "0", count: 64)
        let cursor = try CoreHistoryCursor(opaqueJSON: JSONSerialization.data(withJSONObject: forged))
        var negatives: [[String: Any]] = []
        negatives.append(try await rejected("wrong-scope", status: 403, code: "scope_mismatch") {
            _ = try await transport.page(scope: wrongScope, cursor: nil)
        })
        negatives.append(try await rejected("stale-generation", status: 409, code: "stale_core") {
            _ = try await transport.page(scope: staleScope, cursor: nil)
        })
        negatives.append(try await rejected("tampered-cursor", status: 409, code: "invalid_cursor") {
            _ = try await transport.page(scope: scope, cursor: cursor)
        })
        try require(completion.state.submissionCount == 1 && active.state.submissionCount == 1,
                    "History requests changed operation admission counts")
        return ["status": "passed", "pages": pages, "operations": [completedRecord, cancelledRecord],
                "negative_requests": negatives, "history_request_count": history.state.requestCount]
    }

    @MainActor
    static func main() async {
        do {
            guard let configuration = ProcessInfo.processInfo.environment["AETHERIA_CORE_HISTORY_CONFIG_BASE64"] else {
                throw Failure("Run through clients/ios/scripts/history_network_checks.py")
            }
            let result = try await run(CorePreviewConfiguration(base64Encoded: configuration))
            let data = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
            print("IOS05_HISTORY_PROBE_RESULT " + String(decoding: data, as: UTF8.self))
        } catch {
            let message = (error as? Failure)?.description ?? "Core history network probe failed"
            fputs(message + "\n", stderr)
            exit(1)
        }
    }
}
