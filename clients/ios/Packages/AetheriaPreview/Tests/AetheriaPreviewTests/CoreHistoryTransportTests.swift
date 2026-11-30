import Foundation
import XCTest
@testable import AetheriaPreview

enum HistoryFixtureValues {
    static let scope = CorePreviewScope(bridgeID: String(repeating: "1", count: 32),
                                        coreGeneration: "generation-1", ownerID: "owner",
                                        characterID: "character", conversationID: "conversation")
    static let token = "synthetic_ios05_history_transport_token_123456"

    static func data(_ value: Any) throws -> Data {
        try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    }

    static func binding(scope: CorePreviewScope = HistoryFixtureValues.scope, lifecycle: Int = 1) -> [String: Any] {
        ["owner_id": scope.ownerID, "character_id": scope.characterID, "conversation_id": scope.conversationID,
         "version": 1, "lifecycle": lifecycle, "permission": 1]
    }

    static func cursor(direction: String, anchor: Int, asOf: Int,
                       scope: CorePreviewScope = HistoryFixtureValues.scope, lifecycle: Int = 1) -> [String: Any] {
        binding(scope: scope, lifecycle: lifecycle).merging(
            ["direction": direction, "anchor": anchor, "as_of": asOf, "signature": String(repeating: "a", count: 64)],
            uniquingKeysWith: { _, next in next })
    }

    static func rawPage(_ sequence: [Int] = Array(41...60), asOf: Int = 60,
                        scope: CorePreviewScope = HistoryFixtureValues.scope, lifecycle: Int = 1) -> [String: Any] {
        var value = binding(scope: scope, lifecycle: lifecycle)
        value["as_of"] = asOf
        value["items"] = sequence.map { seq -> [String: Any] in
            let kind = ["user", "assistant", "terminal"][(seq - 1) % 3]
            return ["seq": seq, "operation": "operation-\((seq - 1) / 3)", "turn_id": "turn-\((seq - 1) / 3)",
                    "kind": kind, "state": kind == "terminal" ? "completed" as Any : NSNull(),
                    "source_event_id": kind == "terminal" ? NSNull() : "source-\(seq)" as Any,
                    "message_id": kind == "terminal" ? NSNull() : "message-\(seq)" as Any,
                    "content": kind == "terminal" ? NSNull() : "synthetic history \(seq)" as Any, "content_omitted": 0]
        }
        value["older"] = sequence.first.map { $0 > 1 ? cursor(direction: "older", anchor: $0, asOf: asOf,
                                                             scope: scope, lifecycle: lifecycle) as Any : NSNull() } ?? NSNull()
        value["newer"] = sequence.last.map { $0 < asOf ? cursor(direction: "newer", anchor: $0, asOf: asOf,
                                                              scope: scope, lifecycle: lifecycle) as Any : NSNull() } ?? NSNull()
        return value
    }

    static func envelope(_ payload: Any, field: String = "history", scope: CorePreviewScope = HistoryFixtureValues.scope) -> [String: Any] {
        ["protocol": 1, "bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
         "owner_id": scope.ownerID, "character_id": scope.characterID, "conversation_id": scope.conversationID,
         field: payload]
    }

    static func page(_ sequence: [Int] = Array(41...60), asOf: Int = 60,
                     scope: CorePreviewScope = HistoryFixtureValues.scope, cursor: CoreHistoryCursor? = nil,
                     lifecycle: Int = 1) throws -> CoreHistoryPageEnvelope {
        try CoreHistoryWire.decodePage(data(envelope(rawPage(sequence, asOf: asOf, scope: scope,
                                                            lifecycle: lifecycle), scope: scope)),
                                       scope: scope, cursor: cursor)
    }

    static func configuration(port: Int = 43127) throws -> CorePreviewConfiguration {
        try .init(baseURL: URL(string: "http://127.0.0.1:\(port)")!, token: token, bridgeID: scope.bridgeID)
    }
}

final class CoreHistoryTransportTests: XCTestCase {
    private func decode(_ page: [String: Any], cursor: CoreHistoryCursor? = nil) throws -> CoreHistoryPageEnvelope {
        try CoreHistoryWire.decodePage(HistoryFixtureValues.data(HistoryFixtureValues.envelope(page)),
                                       scope: HistoryFixtureValues.scope, cursor: cursor)
    }

    private func fails(_ expected: CorePreviewError, _ operation: () async throws -> Void,
                       file: StaticString = #filePath, line: UInt = #line) async {
        do { try await operation(); XCTFail("Expected \(expected)", file: file, line: line) }
        catch { XCTAssertEqual(error as? CorePreviewError, expected, file: file, line: line) }
    }

    func testActualHistoryKindsNullableFieldsAndEvidenceEncodingAreRetained() throws {
        let original = HistoryFixtureValues.rawPage()
        let page = try decode(original).page
        XCTAssertEqual(page.items.count, 20)
        XCTAssertEqual(page.items.last?.kind, "terminal")
        XCTAssertNil(page.items.last?.content)
        XCTAssertEqual(page.older?.anchor, 41)
        let encoded = try JSONEncoder().encode(page)
        let evidence = try XCTUnwrap(JSONSerialization.jsonObject(with: encoded) as? NSDictionary)
        XCTAssertEqual(evidence, original as NSDictionary)
        let cursor = try XCTUnwrap(page.older)
        let roundtrip = try CoreHistoryCursor(opaqueJSON: JSONEncoder().encode(cursor))
        XCTAssertEqual(roundtrip, cursor)
    }

    func testEmptyLatestPageIsExplicitAndMalformedEmptyPageIsRejected() throws {
        let empty = try decode(HistoryFixtureValues.rawPage([], asOf: 0)).page
        XCTAssertTrue(empty.items.isEmpty)
        XCTAssertNil(empty.older)
        XCTAssertNil(empty.newer)
        XCTAssertThrowsError(try decode(HistoryFixtureValues.rawPage([], asOf: 60)))
    }

    func testStrictEnvelopeScopeAndFieldSetsRejectCrossAuthorityAndUnknownFields() throws {
        let base = HistoryFixtureValues.envelope(HistoryFixtureValues.rawPage())
        for key in ["bridge_id", "core_generation", "owner_id", "character_id", "conversation_id"] {
            var changed = base
            changed[key] = "other-authority"
            XCTAssertThrowsError(try CoreHistoryWire.decodePage(HistoryFixtureValues.data(changed),
                                                               scope: HistoryFixtureValues.scope, cursor: nil), key)
        }
        for key in ["protocol", "history"] {
            var changed = base
            changed.removeValue(forKey: key)
            XCTAssertThrowsError(try CoreHistoryWire.decodePage(HistoryFixtureValues.data(changed),
                                                               scope: HistoryFixtureValues.scope, cursor: nil), key)
        }
        var extra = base
        extra["prefix"] = NSNull()
        XCTAssertThrowsError(try CoreHistoryWire.decodePage(HistoryFixtureValues.data(extra),
                                                           scope: HistoryFixtureValues.scope, cursor: nil))
        var page = HistoryFixtureValues.rawPage()
        page["owner_id"] = "other-owner"
        XCTAssertThrowsError(try decode(page))
    }

    func testRowsMustBeOrderedUniqueBoundedAndUseKnownKinds() throws {
        XCTAssertThrowsError(try decode(HistoryFixtureValues.rawPage(Array(40...60))))
        for order in [[41, 41, 60], [60, 59], [0, 60], [41, 61]] {
            var page = HistoryFixtureValues.rawPage()
            var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
            rows = Array(rows.prefix(order.count))
            for index in order.indices { rows[index]["seq"] = order[index] }
            page["items"] = rows
            XCTAssertThrowsError(try decode(page))
        }
        for change in ["kind", "turn_id", "content_omitted", "state", "message_id"] {
            var page = HistoryFixtureValues.rawPage()
            var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
            switch change {
            case "kind": rows[0]["kind"] = "invented_role"
            case "turn_id": rows[1]["turn_id"] = "different-turn-for-same-operation"
            case "content_omitted": rows[0]["content_omitted"] = 1
            case "state": rows[0].removeValue(forKey: "state")
            default: rows[1]["message_id"] = rows[0]["message_id"]
            }
            page["items"] = rows
            XCTAssertThrowsError(try decode(page), change)
        }
    }

    func testNumbersRejectBooleansFractionsNegativesAndOverflow() throws {
        let invalid: [Any] = [true, 1.5, -1, "1", NSNull(), NSNumber(value: UInt64.max)]
        for field in ["version", "lifecycle", "permission", "as_of"] {
            for value in invalid {
                var page = HistoryFixtureValues.rawPage()
                page[field] = value
                XCTAssertThrowsError(try decode(page), field)
            }
        }
        var page = HistoryFixtureValues.rawPage()
        var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
        rows[0]["seq"] = true
        page["items"] = rows
        XCTAssertThrowsError(try decode(page))
    }

    func testCursorShapeBindingsAndRequestedDirectionAreValidated() throws {
        let latest = try HistoryFixtureValues.page().page
        let issued = try XCTUnwrap(latest.older)
        let cursor = try CoreHistoryWire.object(issued.opaqueJSON)
        for key in ["owner_id", "character_id", "conversation_id", "lifecycle", "permission", "anchor", "as_of", "direction"] {
            var changed = cursor
            switch key {
            case "lifecycle", "permission": changed[key] = 2
            case "anchor": changed[key] = 40
            case "as_of": changed[key] = 61
            case "direction": changed[key] = "newer"
            default: changed[key] = "different"
            }
            var page = HistoryFixtureValues.rawPage()
            page["older"] = changed
            XCTAssertThrowsError(try decode(page), key)
        }
        for signature in ["short", String(repeating: "G", count: 64), String(repeating: "a", count: 65)] {
            var changed = cursor; changed["signature"] = signature
            XCTAssertThrowsError(try CoreHistoryCursor(opaqueJSON: HistoryFixtureValues.data(changed)))
        }
        XCTAssertThrowsError(try decode(HistoryFixtureValues.rawPage(), cursor: issued))
        let older = try HistoryFixtureValues.page(Array(21...40), cursor: issued).page
        XCTAssertEqual(older.asOf, latest.asOf)
        XCTAssertEqual(older.newer?.anchor, 40)
    }

    func testUnicodePageBudgetAndOmittedContentAreEnforced() throws {
        var page = HistoryFixtureValues.rawPage([60], asOf: 60)
        var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
        rows[0]["content"] = String(repeating: "🌊", count: 11_000)
        page["items"] = rows
        XCTAssertThrowsError(try decode(page)) { XCTAssertEqual($0 as? CorePreviewError, .responseTooLarge) }
        rows[0]["content"] = NSNull()
        rows[0]["content_omitted"] = 1
        page["items"] = rows
        XCTAssertTrue(try decode(page).page.items[0].contentOmitted)
    }

    func testRealHTTPUsesExactReadOnlyBodyAndRoundtripsIssuedCursor() async throws {
        let scope = HistoryFixtureValues.scope
        let initial = try HistoryFixtureValues.page()
        let issued = try XCTUnwrap(initial.page.older)
        let olderData = try HistoryFixtureValues.data(HistoryFixtureValues.envelope(
            HistoryFixtureValues.rawPage(Array(21...40))))
        let latestData = try HistoryFixtureValues.data(HistoryFixtureValues.envelope(HistoryFixtureValues.rawPage()))
        let statusData = try HistoryFixtureValues.data(HistoryFixtureValues.envelope(
            ["history_seq": 63, "lifecycle": 1], field: "history_status"))
        let server = try HTTPFixture { request in
            if request.path == "/ios04/history-status" { return .init(body: statusData) }
            let body = try? JSONSerialization.jsonObject(with: request.body) as? [String: Any]
            return .init(body: body?["cursor"] is NSNull ? latestData : olderData)
        }
        defer { server.stop() }
        let transport = CoreHistoryTransport(configuration: try HistoryFixtureValues.configuration(port: server.port))
        _ = try await transport.page(scope: scope, cursor: nil)
        let older = try await transport.page(scope: scope, cursor: issued)
        let status = try await transport.status(scope: scope)
        XCTAssertEqual(older.page.items.first?.seq, 21)
        XCTAssertEqual(status.historySequence, 63)
        let requests = server.requests
        XCTAssertEqual(requests.count, 3)
        for request in requests {
            XCTAssertEqual(request.method, "POST")
            XCTAssertEqual(request.headers["authorization"], "Bearer \(HistoryFixtureValues.token)")
            XCTAssertEqual(request.headers["content-type"], "application/json")
            let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.body) as? [String: Any])
            var expected: Set<String> = ["bridge_id", "core_generation", "character_id", "conversation_id"]
            if request.path == "/ios04/history" { expected.insert("cursor") }
            XCTAssertEqual(Set(body.keys), expected)
            XCTAssertEqual(body["conversation_id"] as? String, scope.conversationID)
        }
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: requests[1].body) as? [String: Any])
        XCTAssertEqual(body["cursor"] as? NSDictionary, try JSONSerialization.jsonObject(with: issued.opaqueJSON) as? NSDictionary)
    }

    func testTamperedSignatureIsSentUnchangedAndCoreInvalidCursorIsPreserved() async throws {
        let original = try XCTUnwrap(HistoryFixtureValues.page().page.older)
        var fields = try CoreHistoryWire.object(original.opaqueJSON)
        fields["signature"] = String(repeating: "b", count: 64)
        let tampered = try CoreHistoryCursor(opaqueJSON: HistoryFixtureValues.data(fields))
        let error = try HistoryFixtureValues.data(["error": ["code": "invalid_cursor"]])
        let server = try HTTPFixture { _ in .init(status: 400, body: error) }
        defer { server.stop() }
        let transport = CoreHistoryTransport(configuration: try HistoryFixtureValues.configuration(port: server.port))
        await fails(.server(status: 400, code: "invalid_cursor")) {
            _ = try await transport.page(scope: HistoryFixtureValues.scope, cursor: tampered)
        }
        let request = try XCTUnwrap(server.requests.first)
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.body) as? [String: Any])
        XCTAssertEqual((body["cursor"] as? [String: Any])?["signature"] as? String, fields["signature"] as? String)
    }

    func testHistoryTransportRefusesRedirectAndStreamingOversize() async throws {
        let target = try HTTPFixture { _ in .init(body: Data("{}".utf8)) }
        defer { target.stop() }
        let source = try HTTPFixture { _ in
            .init(status: 302, body: Data("{}".utf8), headers: ["Location": "http://127.0.0.1:\(target.port)/leak"])
        }
        defer { source.stop() }
        let redirecting = CoreHistoryTransport(configuration: try HistoryFixtureValues.configuration(port: source.port))
        await fails(.server(status: 302, code: "http_error")) {
            _ = try await redirecting.status(scope: HistoryFixtureValues.scope)
        }
        XCTAssertTrue(target.requests.isEmpty)
        let oversized = try HTTPFixture { _ in
            .init(body: Data(repeating: 65, count: 196_608), omitLength: true)
        }
        defer { oversized.stop() }
        let transport = CoreHistoryTransport(configuration: try HistoryFixtureValues.configuration(port: oversized.port))
        await fails(.responseTooLarge) { _ = try await transport.page(scope: HistoryFixtureValues.scope, cursor: nil) }
    }

    func testRealHTTPRejectsWrongGenerationAndMalformedStatus() async throws {
        var wrongScope = HistoryFixtureValues.envelope(HistoryFixtureValues.rawPage())
        wrongScope["core_generation"] = "stale"
        let replies = [try HistoryFixtureValues.data(wrongScope),
                       try HistoryFixtureValues.data(HistoryFixtureValues.envelope(
                        ["history_seq": true, "lifecycle": 1], field: "history_status"))]
        for (index, data) in replies.enumerated() {
            let server = try HTTPFixture { _ in .init(body: data) }
            let transport = CoreHistoryTransport(configuration: try HistoryFixtureValues.configuration(port: server.port))
            await fails(.invalidResponse) {
                if index == 0 { _ = try await transport.page(scope: HistoryFixtureValues.scope, cursor: nil) }
                else { _ = try await transport.status(scope: HistoryFixtureValues.scope) }
            }
            server.stop()
        }
    }
}
