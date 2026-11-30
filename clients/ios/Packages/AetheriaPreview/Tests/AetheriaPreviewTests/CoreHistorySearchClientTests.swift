import Foundation
import XCTest
@testable import AetheriaPreview

/// Deliberately allows cancelled reads to finish after a replacement request.
private actor ScriptedSearch: CoreHistorySearchTransporting {
    struct SearchRequest: Sendable {
        let query: String
        let speaker: CoreHistorySearchSpeaker
        let cursor: CoreHistorySearchCursor?
    }
    struct LocateRequest: Sendable {
        let target: CoreHistorySearchTarget
        let cursor: CoreHistoryCursor?
    }
    private var searchReplies: [Result<CoreHistorySearchEnvelope, CorePreviewError>]
    private var locateReplies: [Result<CoreHistoryLocationEnvelope, CorePreviewError>]
    private var holdSearch = false
    private var holdLocate = false
    private var pendingSearch: CheckedContinuation<CoreHistorySearchEnvelope, Error>?
    private var pendingLocate: CheckedContinuation<CoreHistoryLocationEnvelope, Error>?
    private(set) var searches: [SearchRequest] = []
    private(set) var locations: [LocateRequest] = []

    init(search: CoreHistorySearchEnvelope, location: CoreHistoryLocationEnvelope) {
        searchReplies = [.success(search)]
        locateReplies = [.success(location)]
    }

    func search(scope: CorePreviewScope, query: String, speaker: CoreHistorySearchSpeaker,
                cursor: CoreHistorySearchCursor?) async throws -> CoreHistorySearchEnvelope {
        searches.append(.init(query: query, speaker: speaker, cursor: cursor))
        if holdSearch {
            holdSearch = false
            return try await withCheckedThrowingContinuation { pendingSearch = $0 }
        }
        let reply = searchReplies[0]
        if searchReplies.count > 1 { searchReplies.removeFirst() }
        return try reply.get()
    }

    func locate(scope: CorePreviewScope, target: CoreHistorySearchTarget,
                cursor: CoreHistoryCursor?) async throws -> CoreHistoryLocationEnvelope {
        locations.append(.init(target: target, cursor: cursor))
        if holdLocate {
            holdLocate = false
            return try await withCheckedThrowingContinuation { pendingLocate = $0 }
        }
        let reply = locateReplies[0]
        if locateReplies.count > 1 { locateReplies.removeFirst() }
        return try reply.get()
    }

    func setSearch(_ replies: [Result<CoreHistorySearchEnvelope, CorePreviewError>], hold: Bool = false) {
        searchReplies = replies; holdSearch = hold
    }
    func setLocation(_ replies: [Result<CoreHistoryLocationEnvelope, CorePreviewError>], hold: Bool = false) {
        locateReplies = replies; holdLocate = hold
    }
    func releaseSearch(_ reply: CoreHistorySearchEnvelope) {
        let continuation = pendingSearch; pendingSearch = nil; continuation?.resume(returning: reply)
    }
    func releaseLocation(_ reply: CoreHistoryLocationEnvelope) {
        let continuation = pendingLocate; pendingLocate = nil; continuation?.resume(returning: reply)
    }
    var hasPendingSearch: Bool { pendingSearch != nil }
    var hasPendingLocation: Bool { pendingLocate != nil }
}

private actor SearchRunningCore: CorePreviewTransporting {
    private(set) var submissions = 0
    private(set) var cancellations = 0
    func session() async throws -> CorePreviewEnvelope {
        .init(scope: SearchFixtureValues.scope, displayName: "Search synthetic Core")
    }
    func submit(scope: CorePreviewScope, operationID: String, text: String) async throws -> CorePreviewEnvelope {
        submissions += 1
        return running(operationID)
    }
    func snapshot(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope { running(operationID) }
    func cancel(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope {
        cancellations += 1
        return .init(scope: scope, operation: .init(id: operationID, turnID: "search-held-turn", turnState: "cancelled",
                                                   response: nil, effectState: nil), accepted: true)
    }
    private func running(_ operation: String) -> CorePreviewEnvelope {
        .init(scope: SearchFixtureValues.scope,
              operation: .init(id: operation, turnID: "search-held-turn", turnState: "running", response: nil, effectState: nil),
              prefix: .init(text: "synthetic prefix", cursor: 1))
    }
}

private struct SearchUnchangedHistory: CoreHistoryTransporting {
    let reply: CoreHistoryPageEnvelope
    func page(scope: CorePreviewScope, cursor: CoreHistoryCursor?) async throws -> CoreHistoryPageEnvelope { reply }
    func status(scope: CorePreviewScope) async throws -> CoreHistoryStatusEnvelope {
        .init(scope: scope, historySequence: reply.page.asOf, lifecycle: reply.page.lifecycle)
    }
}

@MainActor
final class CoreHistorySearchClientTests: XCTestCase {
    private let scope = SearchFixtureValues.scope

    private func server(search: CoreHistorySearchEnvelope? = nil) throws -> ScriptedSearch {
        try ScriptedSearch(search: search ?? SearchFixtureValues.search(), location: SearchFixtureValues.location())
    }
    private func make(_ server: ScriptedSearch) throws -> CoreHistorySearchClient {
        CoreHistorySearchClient(configuration: try HistoryFixtureValues.configuration(), transport: server)
    }
    private func wait(_ condition: () async -> Bool, file: StaticString = #filePath, line: UInt = #line) async throws {
        for _ in 0..<1_000 {
            if await condition() { return }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTFail("Search state did not reach the required condition", file: file, line: line)
    }
    private func settle() async { for _ in 0..<20 { await Task.yield() } }
    private func loaded(_ client: CoreHistorySearchClient, query: String = "synthetic") async throws {
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.search(query: query, speaker: .all))
        try await wait { client.state.results != nil && !client.state.isLoading }
    }

    func testBindingAndEditingAreReadFreeAndRequestsAreSingleFlight() async throws {
        let reply = try SearchFixtureValues.search()
        let server = try server()
        await server.setSearch([.success(reply)], hold: true)
        let client = try make(server)
        defer { client.retire() }
        client.bind(scope: scope, active: true, online: true)
        client.setQuery(" synthetic ", speaker: .all)
        XCTAssertEqual(client.state.requestCount, 0)
        XCTAssertEqual(client.state.query, "")
        XCTAssertTrue(client.search(query: " synthetic ", speaker: .all))
        XCTAssertFalse(client.search(query: "synthetic", speaker: .all))
        XCTAssertFalse(client.continueSearch())
        XCTAssertFalse(client.loadOlderContext())
        try await wait { await server.hasPendingSearch }
        await server.releaseSearch(reply)
        try await wait { client.state.results != nil && !client.state.isLoading }
        XCTAssertEqual(client.state.query, "synthetic")
        XCTAssertEqual(client.state.requestCount, 1)
        XCTAssertGreaterThan(client.state.lastAppliedSearchLease, 0)
        XCTAssertEqual(client.state.lastAppliedLocateLease, 0)
        let requests = await server.searches
        XCTAssertEqual(requests.count, 1)
        XCTAssertEqual(requests.first?.query, "synthetic")
        XCTAssertNil(requests.first?.cursor)
    }

    func testEmptySegmentsContinueWithoutAutomaticScanningOrResultAccumulation() async throws {
        let first = try SearchFixtureValues.search([], next: SearchFixtureValues.cursor(upper: 61, offset: 100), scanned: 128, bytes: 256 * 1024)
        let second = try SearchFixtureValues.search([], next: SearchFixtureValues.cursor(upper: 61, offset: 200),
                                                    cursor: first.search.nextCursor, scanned: 1, bytes: 256 * 1024)
        let hit = try SearchFixtureValues.search([61], next: nil, cursor: second.search.nextCursor)
        let server = try server(search: first)
        await server.setSearch([.success(first), .success(second), .success(hit)])
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        XCTAssertTrue(client.state.results?.items.isEmpty == true)
        XCTAssertTrue(client.state.canContinue)
        await settle()
        XCTAssertEqual(client.state.requestCount, 1)
        let firstLease = client.state.lastAppliedSearchLease
        XCTAssertTrue(client.continueSearch())
        try await wait { client.state.lastAppliedSearchLease > firstLease && !client.state.isLoading }
        XCTAssertEqual(client.state.results, second.search)
        XCTAssertTrue(client.continueSearch())
        try await wait { client.state.results == hit.search && !client.state.isLoading }
        XCTAssertEqual(client.state.results?.items.count, 1)
        XCTAssertFalse(client.state.canContinue)
        let requests = await server.searches
        XCTAssertEqual(requests.count, 3)
        guard requests.count == 3 else { return }
        XCTAssertEqual(requests[1].cursor, first.search.nextCursor)
        XCTAssertEqual(requests[2].cursor, second.search.nextCursor)
    }

    func testLocationContextAndBackKeepTheSameResultSnapshotAndSelection() async throws {
        let search = try SearchFixtureValues.search()
        let item = try XCTUnwrap(search.search.items.first)
        let original = try SearchFixtureValues.location(target: item.target)
        let older = try SearchFixtureValues.location(Array(26...45), target: item.target, cursor: original.location.page.older)
        let returning = try SearchFixtureValues.location(target: item.target, cursor: older.location.page.newer)
        let server = try server()
        await server.setLocation([.success(original), .success(older), .success(returning)])
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        let searchLease = client.state.lastAppliedSearchLease
        XCTAssertTrue(client.locate(item))
        try await wait { client.state.location != nil && !client.state.isLoading }
        XCTAssertTrue(client.loadOlderContext())
        try await wait { client.state.location == older.location && !client.state.isLoading }
        XCTAssertTrue(client.loadNewerContext())
        try await wait { client.state.location == returning.location && !client.state.isLoading }
        let requests = client.state.requestCount
        let locateLease = client.state.lastAppliedLocateLease
        client.backToResults()
        await settle()
        XCTAssertFalse(client.state.isShowingLocation)
        XCTAssertEqual(client.state.results, search.search)
        XCTAssertEqual(client.state.selectedMessageID, item.messageID)
        XCTAssertEqual(client.state.selectedItem, item)
        XCTAssertEqual(client.state.requestCount, requests)
        XCTAssertEqual(client.state.lastAppliedSearchLease, searchLease)
        XCTAssertEqual(client.state.lastAppliedLocateLease, locateLease)
        let locations = await server.locations
        XCTAssertEqual(locations.map(\.target), [item.target, item.target, item.target])
    }

    func testBackRetiresPendingLocationWithoutLateNavigationOrHTTP() async throws {
        let original = try SearchFixtureValues.location()
        let server = try server()
        await server.setLocation([.success(original)], hold: true)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        let results = client.state.results
        let item = try XCTUnwrap(client.state.results?.items.first)
        XCTAssertTrue(client.locate(item))
        try await wait { await server.hasPendingLocation }
        let count = client.state.requestCount
        client.backToResults()
        XCTAssertFalse(client.state.isLoading)
        XCTAssertFalse(client.state.isShowingLocation)
        XCTAssertEqual(client.state.selectedMessageID, item.messageID)
        await server.releaseLocation(original)
        await settle()
        XCTAssertNil(client.state.location)
        XCTAssertEqual(client.state.results, results)
        XCTAssertEqual(client.state.lastAppliedLocateLease, 0)
        XCTAssertEqual(client.state.requestCount, count)
        XCTAssertTrue(client.reloadLocation())
        try await wait { client.state.location != nil && !client.state.isLoading }
        XCTAssertTrue(client.state.isShowingLocation)
    }

    func testEditingAndLiteralQueryReplacementRejectLateOldResults() async throws {
        let old = try SearchFixtureValues.search([55], query: "é", next: nil)
        let new = try SearchFixtureValues.search([52], query: "e\u{301}", next: nil)
        let server = try server(search: old)
        await server.setSearch([.success(old)], hold: true)
        let client = try make(server)
        defer { client.retire() }
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.search(query: "é"))
        try await wait { await server.hasPendingSearch }
        client.setQuery("e\u{301}", speaker: .all)
        XCTAssertNil(client.state.results)
        XCTAssertFalse(client.state.isLoading)
        await server.setSearch([.success(new)])
        XCTAssertTrue(client.search(query: "e\u{301}"))
        try await wait { client.state.results == new.search && !client.state.isLoading }
        let lease = client.state.lastAppliedSearchLease
        await server.releaseSearch(old)
        await settle()
        XCTAssertTrue(CoreHistorySearchQuery.sameBytes(client.state.query, "e\u{301}"))
        XCTAssertEqual(client.state.results, new.search)
        XCTAssertEqual(client.state.lastAppliedSearchLease, lease)
        client.setQuery("e\u{301}", speaker: .assistant)
        XCTAssertNil(client.state.results)
        XCTAssertNil(client.state.location)
        XCTAssertFalse(client.state.canContinue)
    }

    func testDifferentExplicitQueryCanReplacePendingReadWhileSameQueryCannot() async throws {
        let old = try SearchFixtureValues.search()
        let next = try SearchFixtureValues.search([55], query: "other", next: nil)
        let server = try server()
        await server.setSearch([.success(old)], hold: true)
        let client = try make(server)
        defer { client.retire() }
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.search(query: "synthetic"))
        try await wait { await server.hasPendingSearch }
        XCTAssertFalse(client.search(query: "synthetic"))
        await server.setSearch([.success(next)])
        XCTAssertTrue(client.search(query: "other"))
        try await wait { client.state.results == next.search && !client.state.isLoading }
        await server.releaseSearch(old)
        await settle()
        XCTAssertEqual(client.state.query, "other")
        XCTAssertEqual(client.state.results, next.search)
    }

    func testOfflineBackgroundAndResumeKeepPagesButNeverFetchAutomatically() async throws {
        let original = try SearchFixtureValues.location()
        let server = try server()
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        XCTAssertTrue(client.locate(try XCTUnwrap(client.state.results?.items.first)))
        try await wait { client.state.location != nil && !client.state.isLoading }
        let results = client.state.results
        let locateLease = client.state.lastAppliedLocateLease
        await server.setLocation([.success(original)], hold: true)
        XCTAssertTrue(client.reloadLocation())
        try await wait { await server.hasPendingLocation }
        client.bind(scope: scope, active: false, online: true)
        XCTAssertEqual(client.state.results, results)
        XCTAssertEqual(client.state.location, original.location)
        XCTAssertFalse(client.reloadLocation())
        await server.releaseLocation(original)
        await settle()
        XCTAssertEqual(client.state.lastAppliedLocateLease, locateLease)
        client.bind(scope: scope, active: true, online: false)
        XCTAssertFalse(client.search(query: "synthetic"))
        let count = client.state.requestCount
        client.bind(scope: scope, active: true, online: true)
        await settle()
        XCTAssertEqual(client.state.requestCount, count)
        XCTAssertEqual(client.state.results, results)
        XCTAssertTrue(client.reloadLocation())
        try await wait { client.state.lastAppliedLocateLease > locateLease && !client.state.isLoading }
        XCTAssertEqual(client.state.location, original.location)
    }

    func testScopeAndGenerationChangeClearTokensAndLateContext() async throws {
        let original = try SearchFixtureValues.location()
        let server = try server()
        await server.setLocation([.success(original)], hold: true)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        XCTAssertTrue(client.locate(try XCTUnwrap(client.state.results?.items.first)))
        try await wait { await server.hasPendingLocation }
        let changed = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "next-generation", ownerID: scope.ownerID,
                                       characterID: scope.characterID, conversationID: scope.conversationID)
        client.bind(scope: changed, active: true, online: true)
        XCTAssertNil(client.state.results)
        XCTAssertNil(client.state.location)
        XCTAssertNil(client.state.selectedMessageID)
        XCTAssertTrue(client.state.requiresReload)
        XCTAssertTrue(client.state.canSearch)
        await server.releaseLocation(original)
        await settle()
        XCTAssertNil(client.state.results)
        XCTAssertNil(client.state.location)
        XCTAssertEqual(client.state.scope, changed)
        XCTAssertEqual(client.state.error, "history_scope_changed")
    }

    func testTransientFailureKeepsPagesInvalidCursorDisablesAllOldCredentials() async throws {
        let server = try server()
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        XCTAssertTrue(client.locate(try XCTUnwrap(client.state.results?.items.first)))
        try await wait { client.state.location != nil && !client.state.isLoading }
        let results = client.state.results
        let location = client.state.location
        let lease = client.state.lastAppliedLocateLease
        for error in [CorePreviewError.transport, .invalidResponse] {
            await server.setLocation([.failure(error)])
            XCTAssertTrue(client.loadOlderContext())
            try await wait { client.state.error == error.code && !client.state.isLoading }
            XCTAssertEqual(client.state.results, results)
            XCTAssertEqual(client.state.location, location)
            XCTAssertEqual(client.state.lastAppliedLocateLease, lease)
            XCTAssertTrue(client.state.canLoadOlderContext)
        }
        await server.setLocation([.failure(.server(status: 409, code: "invalid_cursor"))])
        XCTAssertTrue(client.loadOlderContext())
        try await wait { client.state.requiresReload && !client.state.isLoading }
        XCTAssertEqual(client.state.results, results)
        XCTAssertEqual(client.state.location, location)
        XCTAssertFalse(client.state.canLocate)
        XCTAssertFalse(client.state.canLoadOlderContext)
        XCTAssertFalse(client.reloadLocation())
        client.backToResults()
        XCTAssertFalse(client.state.canContinue)
        XCTAssertTrue(client.search(query: "synthetic"))
        try await wait { !client.state.requiresReload && !client.state.isLoading }
        XCTAssertNil(client.state.location)
        XCTAssertNil(client.state.selectedMessageID)
    }

    func testIdentityErrorsClearPagesButCapabilityFailureRetainsInput() async throws {
        for code in ["stale_core", "stale_owner", "scope_mismatch", "core_identity_mismatch", "unauthorized"] {
            let server = try server()
            let client = try make(server)
            try await loaded(client)
            await server.setSearch([.failure(.server(status: 409, code: code))])
            XCTAssertTrue(client.continueSearch())
            try await wait { client.state.error == code && !client.state.isLoading }
            XCTAssertNil(client.state.results)
            XCTAssertNil(client.state.location)
            XCTAssertTrue(client.state.requiresReload)
            XCTAssertEqual(client.state.query, "synthetic")
            client.retire()
        }
        let server = try server()
        await server.setSearch([.failure(.server(status: 409, code: "unsupported_history_search"))])
        let client = try make(server)
        defer { client.retire() }
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.search(query: " synthetic "))
        try await wait { client.state.error != nil && !client.state.isLoading }
        XCTAssertEqual(client.state.query, "synthetic")
        XCTAssertEqual(client.state.error, "unsupported_history_search")
        XCTAssertEqual(client.state.requestCount, 1)
    }

    func testIdenticalExplicitReloadsAdvanceOnlyTheirOwnAppliedLease() async throws {
        let server = try server()
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        let first = client.state.lastAppliedSearchLease
        let results = client.state.results
        XCTAssertTrue(client.search(query: "synthetic"))
        try await wait { client.state.lastAppliedSearchLease > first && !client.state.isLoading }
        XCTAssertEqual(client.state.results, results)
        let searchLease = client.state.lastAppliedSearchLease
        XCTAssertTrue(client.locate(try XCTUnwrap(client.state.results?.items.first)))
        try await wait { client.state.location != nil && !client.state.isLoading }
        let location = client.state.location
        let locateLease = client.state.lastAppliedLocateLease
        XCTAssertTrue(client.reloadLocation())
        try await wait { client.state.lastAppliedLocateLease > locateLease && !client.state.isLoading }
        XCTAssertEqual(client.state.location, location)
        XCTAssertEqual(client.state.lastAppliedSearchLease, searchLease)
        client.backToResults()
        await server.setSearch([.failure(.transport)])
        XCTAssertTrue(client.continueSearch())
        try await wait { client.state.error == "transport" && !client.state.isLoading }
        XCTAssertEqual(client.state.lastAppliedSearchLease, searchLease)
        XCTAssertEqual(client.state.results, results)
    }

    func testForeignSelectionAndBlankQueryNeverStartARequest() async throws {
        let server = try server()
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        let foreign = try XCTUnwrap(SearchFixtureValues.search([43], next: nil).search.items.first)
        XCTAssertFalse(client.locate(foreign))
        let count = client.state.requestCount
        XCTAssertFalse(client.search(query: "\u{3000} \n"))
        XCTAssertEqual(client.state.requestCount, count)
        XCTAssertEqual(client.state.error, "invalid_request")
        XCTAssertNil(client.state.results)
        XCTAssertNil(client.state.location)
    }

    func testSearchPreviewAndErrorsPreserveRunningOperationAndOrdinaryHistory() async throws {
        let core = SearchRunningCore()
        let operation = CorePreviewClient(configuration: try HistoryFixtureValues.configuration(), transport: core,
                                          pollIntervalNanoseconds: 10_000_000)
        defer { operation.retire() }
        operation.connect()
        try await wait { operation.state.connection == .online }
        XCTAssertTrue(operation.send(text: "hold"))
        try await wait { operation.state.phase == .streaming }
        let operationID = operation.state.operationID
        let turnID = operation.state.turnID
        let ordinary = try HistoryFixtureValues.page()
        let history = CoreHistoryClient(configuration: try HistoryFixtureValues.configuration(),
                                         transport: SearchUnchangedHistory(reply: ordinary))
        defer { history.retire() }
        history.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(history.loadLatest())
        try await wait { history.state.page != nil && !history.state.isLoading }
        let pageLease = history.state.lastAppliedPageLease
        let server = try server()
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        XCTAssertTrue(client.locate(try XCTUnwrap(client.state.results?.items.first)))
        try await wait { client.state.location != nil && !client.state.isLoading }
        await server.setLocation([.failure(.transport)])
        XCTAssertTrue(client.loadOlderContext())
        try await wait { client.state.error != nil && !client.state.isLoading }
        client.backToResults()
        XCTAssertEqual(operation.state.operationID, operationID)
        XCTAssertEqual(operation.state.turnID, turnID)
        XCTAssertEqual(operation.state.phase, .streaming)
        XCTAssertEqual(operation.state.submissionCount, 1)
        XCTAssertEqual(history.state.page, ordinary.page)
        XCTAssertEqual(history.state.lastAppliedPageLease, pageLease)
        operation.cancel()
        try await wait { operation.state.phase == .interrupted }
        let submissions = await core.submissions
        let cancellations = await core.cancellations
        XCTAssertEqual(submissions, 1)
        XCTAssertEqual(cancellations, 1)
    }
}
