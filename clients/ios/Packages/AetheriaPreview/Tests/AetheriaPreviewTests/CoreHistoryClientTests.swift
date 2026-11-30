import Foundation
import XCTest
@testable import AetheriaPreview

/// Can deliberately complete a cancelled request, exercising client retirement
/// independently of cooperative URLSession cancellation.
private actor ScriptedHistory: CoreHistoryTransporting {
    private var pages: [Result<CoreHistoryPageEnvelope, CorePreviewError>]
    private var statusReply: Result<CoreHistoryStatusEnvelope, CorePreviewError>
    private var holdPage = false
    private var holdStatus = false
    private var pendingPage: CheckedContinuation<CoreHistoryPageEnvelope, Error>?
    private var pendingStatus: CheckedContinuation<CoreHistoryStatusEnvelope, Error>?
    private(set) var pageRequests: [CoreHistoryCursor?] = []
    private(set) var statusRequests = 0

    init(page: CoreHistoryPageEnvelope) {
        pages = [.success(page)]
        statusReply = .success(.init(scope: page.scope, historySequence: page.page.asOf, lifecycle: page.page.lifecycle))
    }

    func page(scope: CorePreviewScope, cursor: CoreHistoryCursor?) async throws -> CoreHistoryPageEnvelope {
        pageRequests.append(cursor)
        if holdPage {
            holdPage = false
            return try await withCheckedThrowingContinuation { pendingPage = $0 }
        }
        let result = pages[0]
        if pages.count > 1 { pages.removeFirst() }
        return try result.get()
    }

    func status(scope: CorePreviewScope) async throws -> CoreHistoryStatusEnvelope {
        statusRequests += 1
        if holdStatus {
            holdStatus = false
            return try await withCheckedThrowingContinuation { pendingStatus = $0 }
        }
        return try statusReply.get()
    }

    func setPages(_ values: [Result<CoreHistoryPageEnvelope, CorePreviewError>], hold: Bool = false) {
        pages = values; holdPage = hold
    }
    func setStatus(_ value: Result<CoreHistoryStatusEnvelope, CorePreviewError>, hold: Bool = false) {
        statusReply = value; holdStatus = hold
    }
    func releasePage(_ reply: CoreHistoryPageEnvelope) {
        let continuation = pendingPage
        pendingPage = nil
        continuation?.resume(returning: reply)
    }
    func releaseStatus(_ reply: CoreHistoryStatusEnvelope) {
        let continuation = pendingStatus
        pendingStatus = nil
        continuation?.resume(returning: reply)
    }
    var hasPendingPage: Bool { pendingPage != nil }
    var hasPendingStatus: Bool { pendingStatus != nil }
}

private actor RunningHistoryTestCore: CorePreviewTransporting {
    private(set) var submissions = 0
    private(set) var queries = 0
    func session() async throws -> CorePreviewEnvelope {
        .init(scope: HistoryFixtureValues.scope, displayName: "Synthetic Core")
    }
    func submit(scope: CorePreviewScope, operationID: String, text: String) async throws -> CorePreviewEnvelope {
        submissions += 1
        return running(operationID)
    }
    func snapshot(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope {
        queries += 1
        return running(operationID)
    }
    func cancel(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope {
        .init(scope: scope, operation: .init(id: operationID, turnID: "held-turn", turnState: "cancelled",
                                           response: nil, effectState: nil), accepted: true)
    }
    private func running(_ operation: String) -> CorePreviewEnvelope {
        .init(scope: HistoryFixtureValues.scope,
              operation: .init(id: operation, turnID: "held-turn", turnState: "running", response: nil, effectState: nil),
              prefix: .init(text: "mock", cursor: 4))
    }
}

@MainActor
final class CoreHistoryClientTests: XCTestCase {
    private let scope = HistoryFixtureValues.scope

    private func make(_ transport: ScriptedHistory) throws -> CoreHistoryClient {
        CoreHistoryClient(configuration: try HistoryFixtureValues.configuration(), transport: transport)
    }

    private func wait(_ condition: () async -> Bool, file: StaticString = #filePath, line: UInt = #line) async throws {
        for _ in 0..<1_000 {
            if await condition() { return }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTFail("History state did not reach the required condition", file: file, line: line)
    }

    private func settle() async {
        for _ in 0..<20 { await Task.yield() }
    }

    private func loaded(_ client: CoreHistoryClient) async throws {
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.loadLatest())
        try await wait { client.state.page != nil && !client.state.isLoading }
    }

    func testBindingIsReadFreeAndOnlyOnePageReadIsInFlight() async throws {
        let latest = try HistoryFixtureValues.page()
        let server = ScriptedHistory(page: latest)
        await server.setPages([.success(latest)], hold: true)
        let client = try make(server)
        defer { client.retire() }
        client.bind(scope: scope, active: true, online: true)
        XCTAssertNil(client.state.page)
        XCTAssertEqual(client.state.requestCount, 0)
        XCTAssertTrue(client.loadLatest())
        XCTAssertFalse(client.loadLatest())
        XCTAssertFalse(client.loadOlder())
        try await wait { await server.hasPendingPage }
        await server.releasePage(latest)
        try await wait { client.state.page == latest.page && !client.state.isLoading }
        XCTAssertEqual(client.state.requestCount, 1)
        XCTAssertGreaterThan(client.state.lastAppliedLease, 0)
        XCTAssertFalse(client.state.hasNewMessages)
    }

    func testFixedSnapshotPaginationAndNewHistoryRequireExplicitLatest() async throws {
        let latest = try HistoryFixtureValues.page()
        let older = try HistoryFixtureValues.page(Array(21...40), cursor: latest.page.older)
        let oldest = try HistoryFixtureValues.page(Array(1...20), cursor: older.page.older)
        let returning = try HistoryFixtureValues.page(Array(21...40), cursor: oldest.page.newer)
        let newest = try HistoryFixtureValues.page(Array(44...63), asOf: 63)
        let server = ScriptedHistory(page: latest)
        await server.setPages([.success(latest), .success(older), .success(oldest), .success(returning), .success(newest)])
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        XCTAssertTrue(client.loadOlder())
        try await wait { client.state.page == older.page && !client.state.isLoading }
        XCTAssertTrue(client.loadOlder())
        try await wait { client.state.page == oldest.page && !client.state.isLoading }
        XCTAssertFalse(client.state.canLoadOlder)
        XCTAssertTrue(client.loadNewer())
        try await wait { client.state.page == returning.page && !client.state.isLoading }
        let page = client.state.page
        let lease = client.state.lastAppliedLease
        await server.setStatus(.success(.init(scope: scope, historySequence: 63, lifecycle: 1)))
        XCTAssertTrue(client.checkForUpdates())
        try await wait { client.state.hasNewMessages && !client.state.isCheckingForUpdates }
        XCTAssertEqual(client.state.page, page)
        XCTAssertGreaterThan(client.state.lastAppliedLease, lease)
        XCTAssertTrue(client.loadLatest())
        try await wait { client.state.page == newest.page && !client.state.isLoading }
        XCTAssertFalse(client.state.hasNewMessages)
        XCTAssertEqual(client.state.page?.items.count, 20)
        let requests = await server.pageRequests
        XCTAssertEqual(requests.count, 5)
        guard requests.count == 5 else { return }
        XCTAssertNil(requests.first ?? nil)
        XCTAssertEqual(requests[1], latest.page.older)
        XCTAssertEqual(requests[2], older.page.older)
        XCTAssertEqual(requests[3], oldest.page.newer)
        XCTAssertNil(requests.last ?? nil)
    }

    func testPageLeaseAdvancesForIdenticalLoadsButNotStatusOrFailures() async throws {
        let latest = try HistoryFixtureValues.page()
        let server = ScriptedHistory(page: latest)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        let firstPageLease = client.state.lastAppliedPageLease
        XCTAssertGreaterThan(firstPageLease, 0)

        XCTAssertTrue(client.checkForUpdates())
        try await wait { client.state.lastAppliedLease > firstPageLease && !client.state.isCheckingForUpdates }
        XCTAssertEqual(client.state.lastAppliedPageLease, firstPageLease)
        XCTAssertEqual(client.state.page, latest.page)

        // Repeating "back to latest" must give the view a new navigation
        // signal even though the returned Core page compares exactly equal.
        XCTAssertTrue(client.loadLatest())
        try await wait { client.state.lastAppliedPageLease > firstPageLease && !client.state.isLoading }
        XCTAssertEqual(client.state.page, latest.page)
        let repeatedPageLease = client.state.lastAppliedPageLease

        await server.setPages([.failure(.transport)])
        XCTAssertTrue(client.loadLatest())
        try await wait { client.state.error == "transport" && !client.state.isLoading }
        XCTAssertEqual(client.state.page, latest.page)
        XCTAssertEqual(client.state.lastAppliedPageLease, repeatedPageLease)
    }

    func testTransportFailureKeepsPageAndInvalidCursorDisablesOldContinuation() async throws {
        let latest = try HistoryFixtureValues.page()
        let server = ScriptedHistory(page: latest)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        await server.setPages([.failure(.transport)])
        XCTAssertTrue(client.loadOlder())
        try await wait { client.state.error == "transport" && !client.state.isLoading }
        XCTAssertEqual(client.state.page, latest.page)
        XCTAssertTrue(client.state.canLoadOlder)
        await server.setPages([.failure(.server(status: 400, code: "invalid_cursor"))])
        XCTAssertTrue(client.loadOlder())
        try await wait { client.state.requiresReload && !client.state.isLoading }
        XCTAssertEqual(client.state.page, latest.page)
        XCTAssertFalse(client.state.canLoadOlder)
        XCTAssertFalse(client.state.canLoadNewer)
        XCTAssertTrue(client.state.canLoadLatest)
        await server.setPages([.success(latest)])
        XCTAssertTrue(client.loadLatest())
        try await wait { !client.state.requiresReload && !client.state.isLoading }
    }

    func testAuthorityErrorsClearPageAndRequireReload() async throws {
        for code in ["stale_core", "stale_owner", "scope_mismatch"] {
            let latest = try HistoryFixtureValues.page()
            let server = ScriptedHistory(page: latest)
            let client = try make(server)
            try await loaded(client)
            await server.setStatus(.failure(.server(status: 409, code: code)))
            XCTAssertTrue(client.checkForUpdates())
            try await wait { client.state.error == code && !client.state.isCheckingForUpdates }
            XCTAssertNil(client.state.page)
            XCTAssertNil(client.state.latestSequence)
            XCTAssertTrue(client.state.requiresReload)
            client.retire()
        }
    }

    func testScopeChangeClearsPageAndRejectsLateOldResponse() async throws {
        let latest = try HistoryFixtureValues.page()
        let older = try HistoryFixtureValues.page(Array(21...40), cursor: latest.page.older)
        let server = ScriptedHistory(page: latest)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        await server.setPages([.success(older)], hold: true)
        XCTAssertTrue(client.loadOlder())
        try await wait { await server.hasPendingPage }
        let changed = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "generation-2",
                                       ownerID: scope.ownerID, characterID: scope.characterID, conversationID: scope.conversationID)
        client.bind(scope: changed, active: true, online: true)
        XCTAssertNil(client.state.page)
        XCTAssertNil(client.state.latestSequence)
        XCTAssertTrue(client.state.requiresReload)
        XCTAssertTrue(client.state.canLoadLatest)
        await server.releasePage(older)
        await settle()
        XCTAssertNil(client.state.page)
        XCTAssertEqual(client.state.scope, changed)
        XCTAssertEqual(client.state.error, "history_scope_changed")
    }

    func testBackgroundAndDisconnectKeepPageWithoutAutomaticReload() async throws {
        let latest = try HistoryFixtureValues.page()
        let server = ScriptedHistory(page: latest)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        await server.setStatus(.success(.init(scope: scope, historySequence: 63, lifecycle: 1)), hold: true)
        XCTAssertTrue(client.checkForUpdates())
        try await wait { await server.hasPendingStatus }
        client.bind(scope: scope, active: false, online: true)
        XCTAssertEqual(client.state.page, latest.page)
        XCTAssertFalse(client.loadLatest())
        await server.releaseStatus(.init(scope: scope, historySequence: 63, lifecycle: 1))
        await settle()
        XCTAssertFalse(client.state.hasNewMessages)
        client.bind(scope: scope, active: true, online: false)
        XCTAssertEqual(client.state.page, latest.page)
        XCTAssertFalse(client.checkForUpdates())
        let requests = client.state.requestCount
        client.bind(scope: scope, active: true, online: true)
        await settle()
        XCTAssertEqual(client.state.requestCount, requests)
        XCTAssertEqual(client.state.page, latest.page)
        XCTAssertTrue(client.checkForUpdates())
        try await wait { client.state.hasNewMessages && !client.state.isCheckingForUpdates }
        XCTAssertEqual(client.state.page, latest.page)
    }

    func testInitialPageReadCoalescesCompletionStatusWithoutMovingSnapshot() async throws {
        let latest = try HistoryFixtureValues.page()
        let server = ScriptedHistory(page: latest)
        await server.setPages([.success(latest)], hold: true)
        await server.setStatus(.success(.init(scope: scope, historySequence: 63, lifecycle: 1)))
        let client = try make(server)
        defer { client.retire() }
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.loadLatest())
        try await wait { await server.hasPendingPage }
        XCTAssertNil(client.state.page)
        XCTAssertTrue(client.checkForUpdates())
        XCTAssertTrue(client.checkForUpdates())
        await server.releasePage(latest)
        try await wait { client.state.hasNewMessages && !client.state.isCheckingForUpdates }
        XCTAssertEqual(client.state.page, latest.page)
        XCTAssertEqual(client.state.requestCount, 2)
        let checks = await server.statusRequests
        XCTAssertEqual(checks, 1)
    }

    func testRegressingStatusIsRejectedAndLifecycleChangeClearsSnapshot() async throws {
        let latest = try HistoryFixtureValues.page()
        let server = ScriptedHistory(page: latest)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        await server.setStatus(.success(.init(scope: scope, historySequence: 63, lifecycle: 1)))
        XCTAssertTrue(client.checkForUpdates())
        try await wait { client.state.latestSequence == 63 && !client.state.isCheckingForUpdates }
        await server.setStatus(.success(.init(scope: scope, historySequence: 61, lifecycle: 1)))
        XCTAssertTrue(client.checkForUpdates())
        try await wait { client.state.error == "invalid_response" && !client.state.isCheckingForUpdates }
        XCTAssertEqual(client.state.latestSequence, 63)
        XCTAssertEqual(client.state.page, latest.page)
        await server.setStatus(.success(.init(scope: scope, historySequence: 63, lifecycle: 2)))
        XCTAssertTrue(client.checkForUpdates())
        try await wait { client.state.requiresReload && !client.state.isCheckingForUpdates }
        XCTAssertNil(client.state.page)
        XCTAssertNil(client.state.latestSequence)
    }

    func testOlderCancelledPageCannotOverwriteNewRequestAfterReturn() async throws {
        let latest = try HistoryFixtureValues.page()
        let older = try HistoryFixtureValues.page(Array(21...40), cursor: latest.page.older)
        let newest = try HistoryFixtureValues.page(Array(44...63), asOf: 63)
        let server = ScriptedHistory(page: latest)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        await server.setPages([.success(older)], hold: true)
        XCTAssertTrue(client.loadOlder())
        try await wait { await server.hasPendingPage }
        client.bind(scope: scope, active: false, online: true)
        client.bind(scope: scope, active: true, online: true)
        await server.setPages([.success(newest)])
        XCTAssertTrue(client.loadLatest())
        try await wait { client.state.page == newest.page && !client.state.isLoading }
        let lease = client.state.lastAppliedLease
        let pageLease = client.state.lastAppliedPageLease
        await server.releasePage(older)
        await settle()
        XCTAssertEqual(client.state.page, newest.page)
        XCTAssertEqual(client.state.lastAppliedLease, lease)
        XCTAssertEqual(client.state.lastAppliedPageLease, pageLease)
    }

    func testHistoryReadsAndFailuresDoNotRetireRunningOperation() async throws {
        let operationServer = RunningHistoryTestCore()
        let operation = CorePreviewClient(configuration: try HistoryFixtureValues.configuration(), transport: operationServer,
                                          pollIntervalNanoseconds: 10_000_000)
        defer { operation.retire() }
        operation.connect()
        try await wait { operation.state.connection == .online }
        XCTAssertTrue(operation.send(text: "hold"))
        try await wait { operation.state.phase == .streaming }
        let identity = operation.state.operationID
        let turn = operation.state.turnID
        let before = await operationServer.queries
        let latest = try HistoryFixtureValues.page()
        let historyServer = ScriptedHistory(page: latest)
        let history = try make(historyServer)
        defer { history.retire() }
        try await loaded(history)
        await historyServer.setPages([.failure(.transport)])
        XCTAssertTrue(history.loadOlder())
        try await wait { history.state.error == "transport" && !history.state.isLoading }
        try await wait { await operationServer.queries > before }
        XCTAssertEqual(operation.state.operationID, identity)
        XCTAssertEqual(operation.state.turnID, turn)
        XCTAssertEqual(operation.state.submissionCount, 1)
        XCTAssertEqual(operation.state.phase, .streaming)
        let submissions = await operationServer.submissions
        XCTAssertEqual(submissions, 1)
    }
}
