import XCTest

@testable import AetheriaPreview

private actor MemoryService: CoreMemoryTransporting {
    enum Mode { case normal, pauseEvidence, pauseWrite, conflict, unavailable }
    private var mode = Mode.normal
    private var version = 1
    private var resume: CheckedContinuation<Void, Never>?
    private(set) var writes: [CoreMemoryCommand] = []
    private(set) var lookups: [CoreMemoryCommand] = []
    func set(_ next: Mode) { mode = next }
    var waiting: Bool { resume != nil }
    func release() {
        resume?.resume()
        resume = nil
    }
    func status(_ scope: CorePreviewScope) -> Int { 1 }
    private var row: CoreMemoryRow {
        .init(
            id: "target", version: version, permissionVersion: 1, status: "pending", memoryType: .fact,
            topic: "preference.drink", subjectActorId: "actor", content: version == 1 ? "喜欢：茶" : "喜欢：咖啡",
            blocks: [], conflicts: [], assisted: nil)
    }
    func candidates(_ scope: CorePreviewScope, _ permission: Int, after: CoreMemoryCursor?) -> CoreMemoryPage<
        CoreMemoryRow
    > {
        .init(items: [row], next: nil)
    }
    func search(_ scope: CorePreviewScope, _ permission: Int, query: CoreMemoryQuery, after: CoreMemoryCursor?)
        -> CoreMemoryPage<CoreMemoryRow>
    {
        .init(items: [], next: nil)
    }
    func inspect(_ scope: CorePreviewScope, _ permission: Int, id: String) -> CoreMemoryRow { row }
    func evidence(_ scope: CorePreviewScope, _ permission: Int, target: CoreMemoryRow, after: CoreMemoryCursor?)
        async -> CoreMemoryPage<CoreMemorySource>
    {
        if mode == .pauseEvidence { await withCheckedContinuation { resume = $0 } }
        return .init(
            items: [
                .init(
                    evidenceId: "e", sourceEventId: "source", conversationId: scope.conversationID,
                    messageId: "msg", turnId: "turn", actorId: "actor", historySeq: 3, sourceKind: "user",
                    permissionVersion: 1, quote: "synthetic")
            ], next: nil)
    }
    func review(_ scope: CorePreviewScope, _ command: CoreMemoryCommand) async throws {
        writes.append(command)
        switch mode {
        case .pauseWrite: await withCheckedContinuation { resume = $0 }
        case .conflict:
            version += 1
            throw CorePreviewError.server(status: 409, code: "version_conflict")
        case .unavailable: throw CorePreviewError.server(status: 502, code: "core_rejected")
        default: break
        }
    }
    func outcome(_ scope: CorePreviewScope, _ command: CoreMemoryCommand) -> CoreMemoryOutcome {
        lookups.append(command)
        return .committed
    }
}

@MainActor
final class CoreMemoryTests: XCTestCase {
    private let service = MemoryService()
    private let scope = ConversationsFixtureValues.scope
    private func ready() async throws -> CoreMemoryClient {
        let client = CoreMemoryClient(service: service)
        client.bind(scope)
        await client.list(candidates: true)
        await client.select(try XCTUnwrap(client.rows.first))
        return client
    }
    private func suspended() async throws {
        let deadline = Date().addingTimeInterval(3)
        while !(await service.waiting) {
            guard Date() < deadline else { throw CorePreviewError.invalidResponse }
            await Task.yield()
        }
    }

    func testLateEvidenceAfterPermissionChangeCannotRestoreSourcesOrText() async throws {
        let client = try await ready()
        await service.set(.pauseEvidence)
        let read = Task { await client.evidence() }
        try await suspended()
        client.invalidate(permission: 3, active: true)
        await service.release()
        await read.value
        XCTAssertTrue(client.sources.isEmpty && client.rows.isEmpty && client.draft.isEmpty)
        XCTAssertNil(client.selected)
    }

    func testHomeRetiresConfirmationEvenWhenSameAnchorAndVersionReappear() async throws {
        let client = try await ready()
        let command = try client.prepare(.accept)
        client.bind(nil)
        client.bind(scope)
        await client.list(candidates: true)
        await client.select(try XCTUnwrap(client.rows.first))
        await client.confirm(command)
        let writes = await service.writes
        XCTAssertTrue(writes.isEmpty)
    }

    func testLateSuccessRetainsFrozenWriteAndOnlyOriginalAnchorCanResolveIt() async throws {
        let client = try await ready()
        await service.set(.pauseWrite)
        let command = try client.prepare(.reject)
        let task = Task { await client.confirm(command) }
        try await suspended()
        client.bind(nil)
        await service.release()
        await task.value
        let foreign = CorePreviewScope(
            bridgeID: scope.bridgeID, coreGeneration: "new", ownerID: scope.ownerID,
            characterID: "other", conversationID: scope.conversationID)
        client.bind(foreign)
        await client.recover()
        var lookups = await service.lookups
        XCTAssertTrue(lookups.isEmpty)
        XCTAssertEqual(client.pending, command)
        client.bind(scope)
        await client.recover()
        lookups = await service.lookups
        let writes = await service.writes
        XCTAssertEqual(lookups, [command])
        XCTAssertEqual(writes, [command])
        XCTAssertNil(client.pending)
        XCTAssertTrue(client.rows.isEmpty && client.sources.isEmpty)
    }

    func testVersionConflictReinspectsAndKeepsDraftForExplicitNewConfirmation() async throws {
        let client = try await ready()
        client.draft = "喜欢：水"
        let command = try client.prepare(.edit)
        await service.set(.conflict)
        await client.confirm(command)
        XCTAssertEqual(client.selected?.version, 2)
        XCTAssertEqual(client.selected?.content, "喜欢：咖啡")
        XCTAssertEqual(client.draft, "喜欢：水")
        let next = try client.prepare(.edit)
        XCTAssertNotEqual(command.key, next.key)
        XCTAssertEqual(next.version, 2)
        let writes = await service.writes
        XCTAssertEqual(writes, [command])
    }

    func testGeneric502FreezesOriginalWithoutAssumingPermissionChange() async throws {
        let client = try await ready()
        await service.set(.unavailable)
        let command = try client.prepare(.reject)
        await client.confirm(command)
        await client.confirm(command)
        XCTAssertEqual(client.pending, command)
        XCTAssertFalse(client.canPrepare(.reject))
        await client.list(candidates: true)
        XCTAssertTrue(client.rows.isEmpty)
        let writes = await service.writes
        XCTAssertEqual(writes, [command])
    }
}
