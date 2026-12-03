import XCTest

@testable import AetheriaPreview

private actor PersonaService: CorePersonaTransporting {
    enum Mode { case normal, projected, delayedDetail, delayedWrite, conflict, missing }
    private var mode = Mode.normal
    private var continuation: CheckedContinuation<Void, Never>?
    private var revision = 0
    private(set) var writes: [PersonaCommand] = []
    private(set) var outcomes: [PersonaCommand] = []
    var waiting: Bool { continuation != nil }
    func set(_ mode: Mode) { self.mode = mode }
    func release() {
        continuation?.resume()
        continuation = nil
    }
    func status(_ scope: CorePreviewScope) -> PersonaStamp {
        PersonaStamp(
            permissionVersion: 1, anchorVersion: 1, personaVersion: 1, controlRevision: revision,
            memoryRevision: 2)
    }
    func document(_ scope: CorePreviewScope, _ stamp: PersonaStamp, version: Int?) async
        -> PersonaDocument
    {
        if mode == .delayedDetail && version != nil {
            await withCheckedContinuation { continuation = $0 }
        }
        return PersonaDocument(
            version: 1, paused: false,
            fields: mode == .projected ? ["interest": PersonaValue(value: "retired", scene: "source")] : [:],
            fieldSchema: [], fieldOrigins: mode == .projected ? ["interest": 1] : [:],
            fieldChanges: nil, reason: nil, evidenceRefs: nil, restoredFrom: nil)
    }
    func versions(_ scope: CorePreviewScope, _ stamp: PersonaStamp, after: PersonaCursor?)
        -> PersonaPage<PersonaVersion>
    {
        .init(items: [], next: nil)
    }
    func candidates(_ scope: CorePreviewScope, _ stamp: PersonaStamp, after: PersonaCursor?)
        -> PersonaPage<PersonaCandidate>
    {
        .init(items: [], next: nil)
    }
    func inspect(_ scope: CorePreviewScope, _ stamp: PersonaStamp, id: String) throws
        -> PersonaCandidate
    {
        throw CorePreviewError.invalidResponse
    }
    func reconcile(_ scope: CorePreviewScope, _ command: PersonaCommand, historical: Bool)
        async throws -> PersonaOutcome
    {
        if historical {
            outcomes.append(command)
            return mode == .missing ? .unknown : .committed
        }
        writes.append(command)
        switch mode {
        case .delayedWrite: await withCheckedContinuation { continuation = $0 }
        case .missing: throw CorePreviewError.transport
        case .conflict:
            revision += 1
            throw CorePreviewError.server(status: 409, code: "version_conflict")
        default: break
        }
        return .committed
    }
}

@MainActor
final class CorePersonaTests: XCTestCase {
    private let service = PersonaService()
    private func scope(_ conversation: String = "a", generation: String = "g") -> CorePreviewScope {
        .init(
            bridgeID: "bridge", coreGeneration: generation, ownerID: "owner", characterID: "character",
            conversationID: conversation)
    }
    private func makeClient() async -> CorePersonaClient {
        let client = CorePersonaClient(service: service)
        client.bind(scope())
        await client.refresh()
        return client
    }
    private func waitForDelay() async throws {
        let deadline = Date().addingTimeInterval(4)
        while !(await service.waiting) {
            if Date() > deadline { throw CorePreviewError.invalidResponse }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
    }
    func testLateVersionPreviewCannotEnterAnotherConversation() async throws {
        let client = await makeClient()
        await service.set(.delayedDetail)
        let old = Task { await client.preview(1) }
        try await waitForDelay()
        client.bind(scope("b"))
        await client.refresh()
        await service.release()
        await old.value
        XCTAssertNil(client.history)
        XCTAssertEqual(client.scope, scope("b"))
    }
    func testDelayedWriteRetainsOriginalKeyAcrossReconnect() async throws {
        let client = await makeClient()
        let cmd = try XCTUnwrap(client.prepare(.pause(true)))
        await service.set(.delayedWrite)
        let old = Task { await client.confirm(cmd) }
        try await waitForDelay()
        client.bind(nil)
        client.bind(scope(generation: "new"))
        await service.release()
        await old.value
        XCTAssertEqual(client.pending, cmd)
        XCTAssertNil(client.current)
        await client.recover()
        let outcomes = await service.outcomes
        XCTAssertEqual(outcomes, [cmd])
        XCTAssertNil(client.pending)
        XCTAssertEqual(client.current?.version, 1)
    }
    func testUnknownBlocksNewKeysAndRebinding() async throws {
        let client = await makeClient()
        let cmd = try XCTUnwrap(client.prepare(.pause(true)))
        await service.set(.missing)
        await client.confirm(cmd)
        await client.confirm(cmd)
        XCTAssertNil(client.prepare(.pause(true)))
        client.bind(scope("b"))
        XCTAssertNil(client.scope)
        await client.recover()
        let writes = await service.writes
        let outcomes = await service.outcomes
        XCTAssertEqual(writes, [cmd])
        XCTAssertEqual(outcomes, [cmd])
        XCTAssertEqual(client.pending, cmd)
    }
    func testConflictPreservesDraftAndRequiresFreshConfirmation() async throws {
        let client = await makeClient()
        client.beginDraft(target: "interest", value: nil)
        client.draftValue = "local"
        await service.set(.conflict)
        let cmd = try XCTUnwrap(client.prepare(.pause(true)))
        await client.confirm(cmd)
        XCTAssertEqual(client.draftValue, "local")
        XCTAssertNil(client.pending)
        XCTAssertEqual(client.stamp?.controlRevision, 1)
        await client.confirm(cmd)
        let writes = await service.writes
        XCTAssertEqual(writes, [cmd])
        let fresh = try XCTUnwrap(client.prepare(.pause(true)))
        XCTAssertNotEqual(fresh.key, cmd.key)
    }
    func testWithdrawnSourceClearsCopiedEditorEvenAtSamePersonaVersion() async {
        await service.set(.projected)
        let client = await makeClient()
        client.beginDraft(target: "interest", value: client.current?.fields["interest"])
        XCTAssertEqual(client.draftValue, "retired")
        await service.set(.normal)
        await client.refresh()
        XCTAssertEqual(client.current?.version, 1)
        XCTAssertNil(client.draftTarget)
        XCTAssertEqual(client.draftValue, "")
    }

    func testValueLimitCountsASCIIEscapes() {
        XCTAssertTrue(PersonaValue(value: String(repeating: "木", count: 35), scene: "abc").valid)
        XCTAssertFalse(PersonaValue(value: String(repeating: "木", count: 35), scene: "abcde").valid)
        XCTAssertFalse(PersonaValue(value: "a\u{1}b", scene: "x").valid)
        XCTAssertFalse(PersonaValue(value: " ", scene: "x").valid)
    }
}
