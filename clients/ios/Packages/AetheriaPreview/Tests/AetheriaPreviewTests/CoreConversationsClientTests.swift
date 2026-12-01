import Foundation
import XCTest
@testable import AetheriaPreview

/// Deliberately finishes cancelled reads to verify lease retirement without
/// relying on the network stack to suppress an old completion.
private actor ScriptedConversations: CoreConversationsTransporting {
    private var replies: [Result<CoreConversationsPageEnvelope, CorePreviewError>]
    private var hold = false
    private var pending: CheckedContinuation<CoreConversationsPageEnvelope, Error>?
    private(set) var requests: [CoreConversationsCursor?] = []

    init(_ reply: CoreConversationsPageEnvelope) { replies = [.success(reply)] }
    func page(scope: CorePreviewScope, cursor: CoreConversationsCursor?) async throws -> CoreConversationsPageEnvelope {
        requests.append(cursor)
        if hold {
            hold = false
            return try await withCheckedThrowingContinuation { pending = $0 }
        }
        let reply = replies[0]
        if replies.count > 1 { replies.removeFirst() }
        return try reply.get()
    }
    func set(_ values: [Result<CoreConversationsPageEnvelope, CorePreviewError>], hold: Bool = false) {
        replies = values
        self.hold = hold
    }
    func release(_ reply: CoreConversationsPageEnvelope) {
        let continuation = pending
        pending = nil
        continuation?.resume(returning: reply)
    }
    var isPending: Bool { pending != nil }
}

@MainActor
final class CoreConversationsClientTests: XCTestCase {
    private let scope = ConversationsFixtureValues.scope
    private func make(_ server: ScriptedConversations) throws -> CoreConversationsClient {
        CoreConversationsClient(configuration: try ConversationsFixtureValues.configuration(), transport: server)
    }
    private func wait(_ condition: () async -> Bool, file: StaticString = #filePath, line: UInt = #line) async throws {
        for _ in 0..<1_000 {
            if await condition() { return }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTFail("Conversation directory did not reach expected state", file: file, line: line)
    }
    private func settle() async { for _ in 0..<20 { await Task.yield() } }
    private func loaded(_ client: CoreConversationsClient) async throws {
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.loadFirst())
        try await wait { client.state.page != nil && !client.state.isLoading }
    }

    func testBindingNeverReadsAndOnlyOneExplicitRequestCanRun() async throws {
        let first = try ConversationsFixtureValues.page()
        let server = ScriptedConversations(first)
        await server.set([.success(first)], hold: true)
        let client = try make(server)
        defer { client.retire() }
        client.bind(scope: scope, active: true, online: true)
        XCTAssertNil(client.state.page)
        XCTAssertEqual(client.state.requestCount, 0)
        XCTAssertTrue(client.loadFirst())
        XCTAssertFalse(client.loadFirst())
        XCTAssertFalse(client.loadNext())
        try await wait { await server.isPending }
        await server.release(first)
        try await wait { client.state.page == first.page && !client.state.isLoading }
        XCTAssertEqual(client.state.requestCount, 1)
        XCTAssertGreaterThan(client.state.lastAppliedLease, 0)
    }

    func testFollowingPageReplacesContentAndRefreshReturnsToExplicitFirstPage() async throws {
        let first = try ConversationsFixtureValues.page()
        let cursor = try XCTUnwrap(first.page.nextCursor)
        let second = try ConversationsFixtureValues.page(Array(17...20), continuation: false, cursor: cursor)
        let server = ScriptedConversations(first)
        await server.set([.success(first), .success(second), .success(first)])
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        let firstLease = client.state.lastAppliedLease
        XCTAssertTrue(client.loadNext())
        try await wait { client.state.page == second.page && !client.state.isLoading }
        XCTAssertEqual(client.state.page?.items.count, 4)
        XCTAssertFalse(client.state.canLoadNext)
        XCTAssertGreaterThan(client.state.lastAppliedLease, firstLease)
        XCTAssertTrue(client.loadFirst())
        try await wait { client.state.page == first.page && !client.state.isLoading }
        let sent = await server.requests
        XCTAssertEqual(sent, [nil, cursor, nil])
        XCTAssertEqual(client.state.requestCount, 3)
    }

    func testDisconnectAndBackgroundRetainSeenPageWithoutAutomaticRecoveryRead() async throws {
        let first = try ConversationsFixtureValues.page()
        let server = ScriptedConversations(first)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        for (active, online) in [(true, false), (false, true), (false, false)] {
            client.bind(scope: scope, active: active, online: online)
            XCTAssertFalse(client.loadFirst())
            XCTAssertFalse(client.loadNext())
            XCTAssertEqual(client.state.page, first.page)
            client.bind(scope: scope, active: true, online: true)
            await settle()
            XCTAssertEqual(client.state.page, first.page)
            XCTAssertEqual(client.state.requestCount, 1)
        }
    }

    func testLateCompletionCannotApplyAfterConversationOrGenerationChanges() async throws {
        for target in [ConversationsFixtureValues.selected("another-conversation"),
                       ConversationsFixtureValues.selected(scope.conversationID, generation: "another-generation")] {
            let first = try ConversationsFixtureValues.page()
            let server = ScriptedConversations(first)
            await server.set([.success(first)], hold: true)
            let client = try make(server)
            client.bind(scope: scope, active: true, online: true)
            XCTAssertTrue(client.loadFirst())
            try await wait { await server.isPending }
            client.bind(scope: target, active: true, online: true)
            XCTAssertNil(client.state.page)
            XCTAssertTrue(client.state.requiresReload)
            XCTAssertEqual(client.state.error, "conversations_scope_changed")
            await server.release(first)
            await settle()
            XCTAssertNil(client.state.page)
            XCTAssertEqual(client.state.lastAppliedLease, 0)
            XCTAssertEqual(client.state.scope, target)
            let current = try ConversationsFixtureValues.page(scope: target)
            await server.set([.success(current)])
            XCTAssertTrue(client.loadFirst())
            try await wait { client.state.page == current.page && !client.state.isLoading }
            XCTAssertFalse(client.state.requiresReload)
            client.retire()
        }
    }

    func testLateCompletionCannotReplaceSeenPageAfterOfflineRoundTripOrRetire() async throws {
        let first = try ConversationsFixtureValues.page()
        let second = try ConversationsFixtureValues.page(Array(17...20), continuation: false, cursor: first.page.nextCursor)
        let server = ScriptedConversations(first)
        let client = try make(server)
        try await loaded(client)
        let applied = client.state.lastAppliedLease
        await server.set([.success(second)], hold: true)
        XCTAssertTrue(client.loadNext())
        try await wait { await server.isPending }
        client.bind(scope: scope, active: true, online: false)
        client.bind(scope: scope, active: true, online: true)
        await server.release(second)
        await settle()
        XCTAssertEqual(client.state.page, first.page)
        XCTAssertEqual(client.state.lastAppliedLease, applied)
        await server.set([.success(second)], hold: true)
        XCTAssertTrue(client.loadNext())
        try await wait { await server.isPending }
        client.retire()
        await server.release(second)
        await settle()
        XCTAssertEqual(client.state, CoreConversationsSession())
    }

    func testInvalidCursorPreservesSeenPageButRequiresExplicitFreshRead() async throws {
        let first = try ConversationsFixtureValues.page()
        let updated = try ConversationsFixtureValues.page(permission: 2)
        let server = ScriptedConversations(first)
        await server.set([.success(first), .failure(.server(status: 409, code: "invalid_cursor")), .success(updated)])
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        XCTAssertTrue(client.loadNext())
        try await wait { client.state.error != nil && !client.state.isLoading }
        XCTAssertEqual(client.state.page, first.page)
        XCTAssertTrue(client.state.requiresReload)
        XCTAssertFalse(client.loadNext())
        XCTAssertTrue(client.loadFirst())
        try await wait { client.state.page == updated.page && !client.state.isLoading }
        XCTAssertFalse(client.state.requiresReload)
        XCTAssertEqual(client.state.page?.parent.permissionVersion, 2)
    }

    func testIdentityFailureClearsPageWhileOrdinaryTransportFailureRetainsIt() async throws {
        let first = try ConversationsFixtureValues.page()
        let server = ScriptedConversations(first)
        let client = try make(server)
        defer { client.retire() }
        try await loaded(client)
        await server.set([.failure(.transport)])
        XCTAssertTrue(client.loadFirst())
        try await wait { client.state.error == "transport" && !client.state.isLoading }
        XCTAssertEqual(client.state.page, first.page)
        await server.set([.failure(.server(status: 409, code: "stale_core"))])
        XCTAssertTrue(client.loadFirst())
        try await wait { client.state.error == "stale_core" && !client.state.isLoading }
        XCTAssertNil(client.state.page)
        XCTAssertTrue(client.state.requiresReload)
    }

    func testForeignReplyOrInvalidConfigurationNeverAdmitsPage() async throws {
        let first = try ConversationsFixtureValues.page()
        let foreign = CoreConversationsPageEnvelope(scope: ConversationsFixtureValues.selected("other"), page: first.page)
        let server = ScriptedConversations(foreign)
        let client = try make(server)
        defer { client.retire() }
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.loadFirst())
        try await wait { client.state.error == "invalid_response" && !client.state.isLoading }
        XCTAssertNil(client.state.page)
        let invalid = CorePreviewScope(bridgeID: "other-bridge", coreGeneration: scope.coreGeneration,
                                       ownerID: scope.ownerID, characterID: scope.characterID, conversationID: scope.conversationID)
        client.bind(scope: invalid, active: true, online: true)
        XCTAssertNil(client.state.scope)
        XCTAssertEqual(client.state.error, "invalid_configuration")
        XCTAssertFalse(client.loadFirst())
    }

    func testSelectionEligibilityKeepsUnknownAndEveryPendingPhaseOnOriginalOperation() {
        var state = CorePreviewSession()
        state.scope = scope
        state.connection = .online
        XCTAssertTrue(state.canSelectConversation)
        state.operationID = "original-operation"
        XCTAssertFalse(state.canSelectConversation)
        for phase in [CorePreviewSession.Phase.submitting, .accepted, .streaming, .cancelRequested, .reconciling, .unknown] {
            state.phase = phase
            XCTAssertFalse(state.canSelectConversation, phase.rawValue)
        }
        for phase in [CorePreviewSession.Phase.completed, .interrupted, .failed] {
            state.phase = phase
            XCTAssertTrue(state.canSelectConversation, phase.rawValue)
        }
        state.isActive = false
        XCTAssertFalse(state.canSelectConversation)
        state.isActive = true
        for connection in [CorePreviewSession.Connection.connecting, .disconnected, .unavailable] {
            state.connection = connection
            XCTAssertFalse(state.canSelectConversation)
        }
    }
}
