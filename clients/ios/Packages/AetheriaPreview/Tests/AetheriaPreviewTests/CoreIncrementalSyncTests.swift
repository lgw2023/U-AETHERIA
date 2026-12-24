import XCTest

@testable import AetheriaPreview

private actor MockIncrementalSyncService: CoreIncrementalSyncTransporting {
    enum Fault {
        case none
        case requireResyncOnce
        case rollbackDetected
        case dropAckOnce
    }

    private var fault: Fault = .none
    private var conversations: [CoreSyncConversationRecord] = []
    private var history: [CoreSyncHistoryRecord] = []
    private var memories: [CoreSyncMemoryRecord] = []
    private var tombstones: [CoreSyncTombstoneRecord] = []
    private var events: [CoreSyncEvent] = []
    private(set) var ackCalls: [(Int, String)] = []

    func setFault(_ next: Fault) { fault = next }

    private func makeCursor(scope: CorePreviewScope, pairingID: String, seq: Int, watermark: Int = 0) throws -> CoreSyncCursor {
        let obj: [String: Any] = [
            "version": 1,
            "owner_id": scope.ownerID,
            "character_id": scope.characterID,
            "pairing_id": pairingID,
            "stream_scope": CoreSyncCursor.streamScope,
            "core_generation": scope.coreGeneration,
            "permission_version": 1,
            "seq": seq,
            "deletion_watermark": watermark,
            "signature": String(repeating: "a", count: 64),
        ]
        let raw = try JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])
        return try CoreSyncCursor(opaqueJSON: raw)
    }

    private func currentDigest() -> String {
        var lines: [String] = []
        for c in conversations.sorted(by: { $0.conversationID < $1.conversationID }) {
            lines.append("C:\(c.conversationID):\(c.version):\(c.state)")
        }
        for h in history.sorted(by: { $0.seq < $1.seq }) {
            let st = h.state ?? "-"
            let ch = h.content.map(CoreSyncWire.sha256UTF8) ?? "-"
            lines.append("H:\(h.seq):\(h.conversationID):\(h.operation):\(h.turnID):\(h.kind):\(st):\(ch)")
        }
        let tset = Set(tombstones.map(\.memoryID))
        for m in memories.sorted(by: { $0.memoryID < $1.memoryID }) where !tset.contains(m.memoryID) {
            lines.append(
                "M:\(m.memoryID):\(m.version):\(m.memoryType):\(m.permissionVersion):"
                    + "\(CoreSyncWire.sha256UTF8(m.topic)):\(CoreSyncWire.sha256UTF8(m.content))")
        }
        for t in tombstones.sorted(by: { $0.memoryID < $1.memoryID }) {
            lines.append("T:\(t.memoryID):\(t.tombstoneSeq)")
        }
        return CoreSyncWire.sha256UTF8(lines.joined(separator: "\n"))
    }

    func appendEvent(_ payload: CoreSyncEventPayload, eventID: String? = nil) {
        let seq = events.count + 1
        let eid = eventID ?? "ev_\(seq)"
        let ph = CoreSyncWire.payloadSHA256(payload)
        let ev: CoreSyncEvent
        switch payload {
        case .conversationUpsert(let conv):
            conversations.removeAll { $0.conversationID == conv.conversationID }
            conversations.append(conv)
            ev = CoreSyncEvent(
                sequenceNo: seq, eventID: eid, eventType: "conversation.upsert",
                entityKind: "conversation", entityID: conv.conversationID,
                entityVersion: conv.version, payload: payload, payloadHash: ph)
        case .historyAppend(let item):
            history.removeAll { $0.seq == item.seq }
            history.append(item)
            ev = CoreSyncEvent(
                sequenceNo: seq, eventID: eid, eventType: "history.append",
                entityKind: "history", entityID: String(item.seq),
                entityVersion: 1, payload: payload, payloadHash: ph)
        case .memoryUpsert(let mem):
            memories.removeAll { $0.memoryID == mem.memoryID }
            memories.append(mem)
            ev = CoreSyncEvent(
                sequenceNo: seq, eventID: eid, eventType: "memory.upsert",
                entityKind: "memory", entityID: mem.memoryID,
                entityVersion: mem.version, payload: payload, payloadHash: ph)
        case .memoryDeleted(let tomb):
            memories.removeAll { $0.memoryID == tomb.memoryID }
            tombstones.removeAll { $0.memoryID == tomb.memoryID }
            tombstones.append(tomb)
            ev = CoreSyncEvent(
                sequenceNo: seq, eventID: eid, eventType: "memory.deleted",
                entityKind: "memory", entityID: tomb.memoryID,
                entityVersion: tomb.tombstoneSeq, payload: payload, payloadHash: ph)
        }
        events.append(ev)
    }

    func snapshot(
        scope: CorePreviewScope,
        pairingID: String,
        localProgress: CoreSyncLocalProgress?,
        allowResync: Bool
    ) async throws -> CoreSyncSnapshot {
        if fault == .rollbackDetected && !allowResync {
            throw CorePreviewError.server(status: 409, code: "rollback_detected")
        }
        if allowResync && fault == .rollbackDetected {
            fault = .none
        }
        let seq = events.count
        return CoreSyncSnapshot(
            ownerID: scope.ownerID,
            characterID: scope.characterID,
            pairingID: pairingID,
            coreGeneration: scope.coreGeneration,
            permissionVersion: 1,
            capturedSeq: seq,
            deletionWatermark: 0,
            conversations: conversations,
            history: history,
            memories: memories,
            tombstones: tombstones,
            nextCursor: try makeCursor(scope: scope, pairingID: pairingID, seq: seq),
            stateDigest: currentDigest())
    }

    func page(
        scope: CorePreviewScope,
        pairingID: String,
        cursor: CoreSyncCursor,
        limit: Int,
        localProgress: CoreSyncLocalProgress
    ) async throws -> CoreSyncPage {
        if fault == .rollbackDetected {
            throw CorePreviewError.server(status: 409, code: "rollback_detected")
        }
        if fault == .requireResyncOnce {
            fault = .none
            throw CorePreviewError.server(status: 409, code: "resync_required")
        }
        let remaining = events.filter { $0.sequenceNo > cursor.sequenceNo }
        let slice = Array(remaining.prefix(limit))
        let nextSeq = slice.last?.sequenceNo ?? cursor.sequenceNo
        return CoreSyncPage(
            pairingID: pairingID,
            permissionVersion: 1,
            fromSeq: cursor.sequenceNo,
            capturedSeq: events.count,
            deletionWatermark: 0,
            items: slice,
            hasMore: remaining.count > limit,
            nextCursor: try makeCursor(scope: scope, pairingID: pairingID, seq: nextSeq))
    }

    func acknowledge(
        scope: CorePreviewScope,
        pairingID: String,
        confirmedSeq: Int,
        stateDigest: String
    ) async throws -> CoreSyncAckReceipt {
        ackCalls.append((confirmedSeq, stateDigest))
        if fault == .dropAckOnce {
            fault = .none
            throw CorePreviewError.transport
        }
        return CoreSyncAckReceipt(
            pairingID: pairingID,
            confirmedSeq: confirmedSeq,
            stateDigest: stateDigest,
            status: ackCalls.count == 1 ? "initialized" : "advanced")
    }
}

@MainActor
final class CoreIncrementalSyncTests: XCTestCase {
    private let scope = ConversationsFixtureValues.scope

    func testSnapshotIncrementalPagesTombstoneSupremacyAndAtomicRollback() async throws {
        let service = MockIncrementalSyncService()
        await service.appendEvent(
            .conversationUpsert(
                .init(conversationID: scope.conversationID, state: "active", version: 1, createdAt: 1000)))

        let client = CoreIncrementalSyncClient(transport: service, pairingID: "iphone_test", pageSize: 1)
        client.bind(scope)
        await client.syncOnce()
        XCTAssertEqual(client.projection.confirmedSeq, 1)
        XCTAssertNil(client.lastErrorCode)

        await service.appendEvent(
            .historyAppend(
                .init(
                    seq: 1, conversationID: scope.conversationID, operation: "op_1",
                    turnID: "turn_1", kind: "user", state: nil, content: "喜欢桂花乌龙茶")))
        await service.appendEvent(
            .memoryUpsert(
                .init(
                    memoryID: "mem_1", version: 1, memoryType: "fact",
                    topic: "preference.tea", content: "桂花乌龙茶", permissionVersion: 1)))
        await service.appendEvent(
            .memoryDeleted(.init(memoryID: "mem_1", tombstoneSeq: 1, createdAt: 2000)))

        await client.syncOnce()
        XCTAssertEqual(client.projection.confirmedSeq, 4)
        XCTAssertNil(client.projection.memories["mem_1"])
        XCTAssertNotNil(client.projection.tombstones["mem_1"])

        var copy = client.projection
        let badEvent = CoreSyncEvent(
            sequenceNo: 5,
            eventID: "ev_bad",
            eventType: "memory.upsert",
            entityKind: "memory",
            entityID: "mem_1",
            entityVersion: 2,
            payload: .memoryUpsert(
                .init(
                    memoryID: "mem_1", version: 2, memoryType: "fact",
                    topic: "preference.tea", content: "幽灵复活", permissionVersion: 1)),
            payloadHash: String(repeating: "f", count: 64))
        let badPage = CoreSyncPage(
            pairingID: "iphone_test",
            permissionVersion: 1,
            fromSeq: 4,
            capturedSeq: 5,
            deletionWatermark: 0,
            items: [badEvent],
            hasMore: false,
            nextCursor: try XCTUnwrap(copy.cursor))
        XCTAssertThrowsError(try copy.applyPage(badPage, scope: scope, pairingID: "iphone_test"))
        XCTAssertEqual(copy.confirmedSeq, 4)
        XCTAssertNil(copy.memories["mem_1"])
    }

    func testResyncRequiredRecoveryAndRollbackDetectedSafetyFreeze() async throws {
        let service = MockIncrementalSyncService()
        await service.appendEvent(
            .conversationUpsert(
                .init(conversationID: scope.conversationID, state: "active", version: 1, createdAt: 1000)))

        let client = CoreIncrementalSyncClient(transport: service, pairingID: "iphone_test", pageSize: 2)
        client.bind(scope)
        await client.syncOnce()
        let oldCheckpoint = client.projection

        await service.appendEvent(
            .memoryUpsert(
                .init(
                    memoryID: "mem_2", version: 1, memoryType: "fact",
                    topic: "habit", content: "早起跑步", permissionVersion: 1)))
        await service.setFault(.requireResyncOnce)
        await client.syncOnce()
        XCTAssertEqual(client.projection.confirmedSeq, 2)
        XCTAssertEqual(client.projection.memories["mem_2"]?.content, "早起跑步")

        client.restoreLocalProjection(oldCheckpoint)
        await service.setFault(.rollbackDetected)
        await client.syncOnce()
        XCTAssertTrue(client.rollbackBlocked)
        XCTAssertEqual(client.lastErrorCode, "rollback_detected")
        XCTAssertEqual(client.projection.confirmedSeq, 1)

        await client.syncOnce()
        XCTAssertTrue(client.rollbackBlocked)
        XCTAssertEqual(client.projection.confirmedSeq, 1)

        await client.syncOnce(allowExplicitResync: true)
        XCTAssertFalse(client.rollbackBlocked)
        XCTAssertNil(client.lastErrorCode)
        XCTAssertEqual(client.projection.confirmedSeq, 2)
    }
}
