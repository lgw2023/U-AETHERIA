import Foundation
import XCTest
@testable import AetheriaPreview

enum SearchFixtureValues {
    static let scope = HistoryFixtureValues.scope
    static let query = "synthetic"

    static func target(_ seq: Int = 55, query: String = SearchFixtureValues.query, asOf: Int = 80,
                       scope: CorePreviewScope = SearchFixtureValues.scope) -> [String: Any] {
        ["protocol": "locate-v1", "owner_id": scope.ownerID, "character_id": scope.characterID,
         "conversation_id": scope.conversationID, "lifecycle": 1, "permission": 1, "seq": seq,
         "message_id": "message-\(seq)", "operation": "operation-\((seq - 1) / 3)",
         "turn_id": "turn-\((seq - 1) / 3)", "query": query, "as_of": asOf,
         "signature": String(repeating: "b", count: 64)]
    }

    static func cursor(upper: Int = 46, offset: Int = 0, query: String = SearchFixtureValues.query,
                       speaker: CoreHistorySearchSpeaker = .all, asOf: Int = 80) -> [String: Any] {
        ["protocol": "literal-v1", "owner_id": scope.ownerID, "character_id": scope.characterID,
         "conversation_id": scope.conversationID, "lifecycle": 1, "permission": 1,
         "speaker": speaker.rawValue, "query_hash": CoreHistorySearchQuery.hash(query), "order": "seq_desc",
         "as_of": asOf, "upper": upper, "offset": offset, "signature": String(repeating: "a", count: 64)]
    }

    static func item(_ seq: Int, query: String = SearchFixtureValues.query, asOf: Int = 80) -> [String: Any] {
        let kind = (seq - 1) % 3 == 0 ? "user" : "assistant"
        return ["seq": seq, "message_id": "message-\(seq)", "operation": "operation-\((seq - 1) / 3)",
                "turn_id": "turn-\((seq - 1) / 3)", "conversation_id": scope.conversationID, "kind": kind,
                "occurred_at": kind == "user" ? NSNull() : 42 as Any, "title": NSNull(),
                "number": 1, "state": "active", "lifecycle": 1, "summary": "\(query) history \(seq)",
                "target": target(seq, query: query, asOf: asOf)]
    }

    static func rawSearch(_ sequences: [Int] = [55, 52, 49], query: String = SearchFixtureValues.query,
                          asOf: Int = 80, next: [String: Any]? = SearchFixtureValues.cursor(),
                          scanned: Int? = nil, bytes: Int? = nil) -> [String: Any] {
        ["items": sequences.map { item($0, query: query, asOf: asOf) }, "next_cursor": next as Any? ?? NSNull(),
         "as_of": asOf, "scanned": scanned ?? sequences.count, "scanned_bytes": bytes ?? sequences.count * 64]
    }

    static func searchEnvelope(_ value: [String: Any], query: String = SearchFixtureValues.query,
                               speaker: CoreHistorySearchSpeaker = .all) -> [String: Any] {
        var envelope = HistoryFixtureValues.envelope(value, field: "search")
        envelope["query"] = query
        envelope["speaker"] = speaker.rawValue
        return envelope
    }

    static func search(_ sequences: [Int] = [55, 52, 49], query: String = SearchFixtureValues.query,
                       speaker: CoreHistorySearchSpeaker = .all, asOf: Int = 80,
                       next: [String: Any]? = SearchFixtureValues.cursor(),
                       cursor: CoreHistorySearchCursor? = nil,
                       scanned: Int? = nil, bytes: Int? = nil) throws -> CoreHistorySearchEnvelope {
        try CoreHistorySearchWire.decodeSearch(
            HistoryFixtureValues.data(searchEnvelope(rawSearch(sequences, query: query, asOf: asOf, next: next,
                                                               scanned: scanned, bytes: bytes), query: query, speaker: speaker)),
            scope: scope, query: query, speaker: speaker, cursor: cursor)
    }

    static func rawLocation(_ sequences: [Int] = Array(46...65), asOf: Int = 80) -> [String: Any] {
        ["page": HistoryFixtureValues.rawPage(sequences, asOf: asOf), "state": "active", "character_state": "active"]
    }

    static func location(_ sequences: [Int] = Array(46...65), asOf: Int = 80,
                         target: CoreHistorySearchTarget? = nil, cursor: CoreHistoryCursor? = nil) throws -> CoreHistoryLocationEnvelope {
        let issued = try target ?? CoreHistorySearchTarget(opaqueJSON: HistoryFixtureValues.data(self.target()))
        return try CoreHistorySearchWire.decodeLocation(
            HistoryFixtureValues.data(HistoryFixtureValues.envelope(rawLocation(sequences, asOf: asOf), field: "location")),
            scope: scope, target: issued, cursor: cursor)
    }
}

final class CoreHistorySearchTransportTests: XCTestCase {
    private func decode(_ value: [String: Any], query: String = SearchFixtureValues.query,
                        speaker: CoreHistorySearchSpeaker = .all, cursor: CoreHistorySearchCursor? = nil) throws -> CoreHistorySearchEnvelope {
        try CoreHistorySearchWire.decodeSearch(
            HistoryFixtureValues.data(SearchFixtureValues.searchEnvelope(value, query: query, speaker: speaker)),
            scope: SearchFixtureValues.scope, query: query, speaker: speaker, cursor: cursor)
    }

    private func fails(_ expected: CorePreviewError, _ operation: () async throws -> Void,
                       file: StaticString = #filePath, line: UInt = #line) async {
        do { try await operation(); XCTFail("Expected \(expected)", file: file, line: line) }
        catch { XCTAssertEqual(error as? CorePreviewError, expected, file: file, line: line) }
    }

    func testPythonTrimCodePointBudgetAndLiteralQueryIdentity() throws {
        let whitespace = "\u{001c}\u{0085}\u{00a0}\u{1680}\u{2007}\u{202f}\u{205f}\u{3000}\t\n"
        XCTAssertEqual(try CoreHistorySearchQuery.normalize(whitespace + "a  b" + whitespace), "a  b")
        let longest = String(repeating: "🌱", count: 128)
        XCTAssertEqual(try CoreHistorySearchQuery.normalize(longest).unicodeScalars.count, 128)
        XCTAssertThrowsError(try CoreHistorySearchQuery.normalize(longest + "a"))
        XCTAssertThrowsError(try CoreHistorySearchQuery.normalize(String(repeating: "e\u{301}", count: 65)))
        XCTAssertThrowsError(try CoreHistorySearchQuery.normalize(whitespace))
        XCTAssertEqual(try CoreHistorySearchQuery.normalize("\u{200b}x\u{200b}"), "\u{200b}x\u{200b}")
        XCTAssertEqual(CoreHistorySearchQuery.hash("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        XCTAssertFalse(CoreHistorySearchQuery.sameBytes("é", "e\u{301}"))
        XCTAssertNotEqual(CoreHistorySearchQuery.hash("é"), CoreHistorySearchQuery.hash("e\u{301}"))
    }

    func testEvidenceEncodingRetainsEveryNullableFieldAndOpaqueToken() throws {
        let raw = SearchFixtureValues.rawSearch()
        let page = try decode(raw).search
        XCTAssertEqual(try JSONSerialization.jsonObject(with: JSONEncoder().encode(page)) as? NSDictionary, raw as NSDictionary)
        let cursor = try XCTUnwrap(page.nextCursor)
        XCTAssertEqual(try CoreHistorySearchCursor(opaqueJSON: JSONEncoder().encode(cursor)), cursor)
        let target = try XCTUnwrap(page.items.first?.target)
        XCTAssertEqual(try CoreHistorySearchTarget(opaqueJSON: JSONEncoder().encode(target)), target)
        XCTAssertNil(page.items.first?.occurredAt)
        XCTAssertNil(page.items.first?.title)
        let location = try SearchFixtureValues.location().location
        XCTAssertEqual(try JSONSerialization.jsonObject(with: JSONEncoder().encode(location)) as? NSDictionary,
                       SearchFixtureValues.rawLocation() as NSDictionary)
    }

    func testEmptyScanCanContinueOnSameMessageWithIncreasingOffset() throws {
        let incoming = try CoreHistorySearchCursor(opaqueJSON: HistoryFixtureValues.data(SearchFixtureValues.cursor(upper: 61, offset: 100)))
        let empty = SearchFixtureValues.rawSearch([], next: SearchFixtureValues.cursor(upper: 61, offset: 200), scanned: 1, bytes: 256 * 1024)
        let page = try decode(empty, cursor: incoming).search
        XCTAssertTrue(page.items.isEmpty)
        XCTAssertEqual(page.nextCursor?.upper, 61)
        XCTAssertEqual(page.nextCursor?.offset, 200)
        let hit = try decode(SearchFixtureValues.rawSearch([61], next: nil), cursor: page.nextCursor).search
        XCTAssertEqual(hit.items.first?.seq, 61)
        for position in [(61, 100), (61, 99), (62, 201)] {
            let bad = SearchFixtureValues.rawSearch([], next: SearchFixtureValues.cursor(upper: position.0, offset: position.1), scanned: 1, bytes: 1)
            XCTAssertThrowsError(try decode(bad, cursor: incoming))
        }
        XCTAssertTrue(try decode(SearchFixtureValues.rawSearch([], asOf: 0, next: nil)).search.items.isEmpty)
    }

    func testResultsRejectOrderingDuplicatesWrongKindAndUnboundIdentity() throws {
        for sequence in [[52, 55], [55, 55], [81], Array(stride(from: 79, through: 19, by: -3))] {
            XCTAssertThrowsError(try decode(SearchFixtureValues.rawSearch(sequence, next: nil)))
        }
        for key in ["message_id", "operation", "turn_id", "conversation_id", "kind", "lifecycle", "state"] {
            var raw = SearchFixtureValues.rawSearch()
            var items = try XCTUnwrap(raw["items"] as? [[String: Any]])
            items[0][key] = key == "lifecycle" ? 2 as Any : "wrong"
            raw["items"] = items
            XCTAssertThrowsError(try decode(raw), key)
        }
        var raw = SearchFixtureValues.rawSearch()
        var items = try XCTUnwrap(raw["items"] as? [[String: Any]])
        items[1]["message_id"] = items[0]["message_id"]
        var target = try XCTUnwrap(items[1]["target"] as? [String: Any])
        target["message_id"] = items[0]["message_id"]
        items[1]["target"] = target
        raw["items"] = items
        XCTAssertThrowsError(try decode(raw))
    }

    func testStrictShapeNumbersAndByteBudgetsAreChecked() throws {
        for field in ["as_of", "scanned", "scanned_bytes"] {
            for value in [true, -1, 1.5, "1", NSNull(), NSNumber(value: UInt64.max)] as [Any] {
                var raw = SearchFixtureValues.rawSearch()
                raw[field] = value
                XCTAssertThrowsError(try decode(raw), field)
            }
        }
        for pair in [("scanned", 129), ("scanned_bytes", 256 * 1024 + 1)] {
            var raw = SearchFixtureValues.rawSearch(); raw[pair.0] = pair.1
            XCTAssertThrowsError(try decode(raw))
        }
        for missing in ["items", "next_cursor", "as_of", "scanned", "scanned_bytes"] {
            var raw = SearchFixtureValues.rawSearch(); raw.removeValue(forKey: missing)
            XCTAssertThrowsError(try decode(raw))
        }
        var raw = SearchFixtureValues.rawSearch()
        var items = try XCTUnwrap(raw["items"] as? [[String: Any]])
        items[0].removeValue(forKey: "title")
        raw["items"] = items
        XCTAssertThrowsError(try decode(raw))
        items = [SearchFixtureValues.item(55)]
        items[0]["summary"] = String(repeating: "🌊", count: 11_000)
        raw["items"] = items
        XCTAssertThrowsError(try decode(raw)) { XCTAssertEqual($0 as? CorePreviewError, .responseTooLarge) }
    }

    func testQueryEchoHashSpeakerAndSnapshotMustMatchLiterally() throws {
        let canonical = "é"
        let decomposed = "e\u{301}"
        let raw = SearchFixtureValues.rawSearch([55], query: canonical, next: nil)
        let envelope = SearchFixtureValues.searchEnvelope(raw, query: canonical)
        XCTAssertThrowsError(try CoreHistorySearchWire.decodeSearch(HistoryFixtureValues.data(envelope),
            scope: SearchFixtureValues.scope, query: decomposed, speaker: .all, cursor: nil))
        XCTAssertThrowsError(try decode(raw, query: decomposed))
        XCTAssertThrowsError(try decode(SearchFixtureValues.rawSearch(), speaker: .assistant))
        for key in ["query_hash", "speaker", "permission", "lifecycle", "as_of", "conversation_id"] {
            var raw = SearchFixtureValues.rawSearch()
            var cursor = try XCTUnwrap(raw["next_cursor"] as? [String: Any])
            switch key {
            case "query_hash": cursor[key] = String(repeating: "0", count: 64)
            case "permission", "lifecycle": cursor[key] = 2
            case "as_of": cursor[key] = 81
            case "speaker": cursor[key] = "user"
            default: cursor[key] = "different"
            }
            raw["next_cursor"] = cursor
            XCTAssertThrowsError(try decode(raw), key)
        }
        let initial = try SearchFixtureValues.search()
        XCTAssertThrowsError(try decode(SearchFixtureValues.rawSearch([43], asOf: 81, next: nil), cursor: initial.search.nextCursor))
    }

    func testCursorAndTargetRejectExtraFieldsBooleanIntegersAndMalformedSignatures() throws {
        for isTarget in [false, true] {
            let raw = isTarget ? SearchFixtureValues.target() : SearchFixtureValues.cursor()
            let parse: ([String: Any]) throws -> Void = { object in
                if isTarget { _ = try CoreHistorySearchTarget(opaqueJSON: HistoryFixtureValues.data(object)) }
                else { _ = try CoreHistorySearchCursor(opaqueJSON: HistoryFixtureValues.data(object)) }
            }
            for key in ["lifecycle", "permission", "as_of"] {
                var object = raw; object[key] = true
                XCTAssertThrowsError(try parse(object))
            }
            for signature in ["short", String(repeating: "G", count: 64), String(repeating: "a", count: 65)] {
                var object = raw; object["signature"] = signature
                XCTAssertThrowsError(try parse(object))
            }
            var extra = raw; extra["operation_to_cancel"] = "unrelated"
            XCTAssertThrowsError(try parse(extra))
            var missing = raw; missing.removeValue(forKey: "conversation_id")
            XCTAssertThrowsError(try parse(missing))
        }
        var target = SearchFixtureValues.target(); target["query"] = " synthetic "
        XCTAssertThrowsError(try CoreHistorySearchTarget(opaqueJSON: HistoryFixtureValues.data(target)))
    }

    func testCenteredLocationHasItsOwnValidationWithoutWeakeningLatestPage() throws {
        let issued = try XCTUnwrap(SearchFixtureValues.search().search.items.first?.target)
        let reply = try SearchFixtureValues.location(target: issued)
        XCTAssertNotNil(reply.location.page.older)
        XCTAssertNotNil(reply.location.page.newer)
        XCTAssertFalse(reply.location.page.validatesRequest(cursor: nil))
        XCTAssertThrowsError(try CoreHistoryWire.decodePage(
            HistoryFixtureValues.data(HistoryFixtureValues.envelope(HistoryFixtureValues.rawPage(Array(46...65), asOf: 80))),
            scope: SearchFixtureValues.scope, cursor: nil))
        let older = try SearchFixtureValues.location(Array(26...45), target: issued, cursor: reply.location.page.older)
        XCTAssertEqual(older.location.page.asOf, reply.location.page.asOf)
        XCTAssertThrowsError(try SearchFixtureValues.location(Array(26...45), target: issued))
        for key in ["message_id", "operation", "turn_id", "content"] {
            var raw = SearchFixtureValues.rawLocation()
            var page = try XCTUnwrap(raw["page"] as? [String: Any])
            var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
            let index = try XCTUnwrap(rows.firstIndex { $0["seq"] as? Int == issued.seq })
            rows[index][key] = "incorrect"
            page["items"] = rows; raw["page"] = page
            XCTAssertThrowsError(try CoreHistorySearchWire.decodeLocation(
                HistoryFixtureValues.data(HistoryFixtureValues.envelope(raw, field: "location")),
                scope: SearchFixtureValues.scope, target: issued, cursor: nil), key)
        }
    }

    func testOmittedOriginalIsExplicitAndNeverMatchedAgainstDisplayPlaceholder() throws {
        let target = try CoreHistorySearchTarget(opaqueJSON: HistoryFixtureValues.data(SearchFixtureValues.target(query: "omitted")))
        var raw = SearchFixtureValues.rawLocation()
        var page = try XCTUnwrap(raw["page"] as? [String: Any])
        var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
        let index = try XCTUnwrap(rows.firstIndex { $0["seq"] as? Int == target.seq })
        rows[index]["content"] = NSNull(); rows[index]["content_omitted"] = 1
        page["items"] = rows; raw["page"] = page
        let reply = try CoreHistorySearchWire.decodeLocation(
            HistoryFixtureValues.data(HistoryFixtureValues.envelope(raw, field: "location")),
            scope: SearchFixtureValues.scope, target: target, cursor: nil)
        XCTAssertNil(reply.location.page.items[index].content)
        XCTAssertTrue(reply.location.page.items[index].contentOmitted)
    }

    func testRealHTTPUsesExactBodiesAndRoundtripsBothSignedTokens() async throws {
        let first = try SearchFixtureValues.search()
        let cursor = try XCTUnwrap(first.search.nextCursor)
        let target = try XCTUnwrap(first.search.items.first?.target)
        let searchData = try HistoryFixtureValues.data(SearchFixtureValues.searchEnvelope(SearchFixtureValues.rawSearch()))
        let nextData = try HistoryFixtureValues.data(SearchFixtureValues.searchEnvelope(SearchFixtureValues.rawSearch([43, 40], next: nil)))
        let locationData = try HistoryFixtureValues.data(HistoryFixtureValues.envelope(SearchFixtureValues.rawLocation(), field: "location"))
        let server = try HTTPFixture { request in
            if request.path == "/ios04/history-locate" { return .init(body: locationData) }
            let body = try? JSONSerialization.jsonObject(with: request.body) as? [String: Any]
            return .init(body: body?["cursor"] is NSNull ? searchData : nextData)
        }
        defer { server.stop() }
        let transport = CoreHistorySearchTransport(configuration: try HistoryFixtureValues.configuration(port: server.port))
        _ = try await transport.search(scope: SearchFixtureValues.scope, query: " synthetic ", speaker: .all, cursor: nil)
        _ = try await transport.search(scope: SearchFixtureValues.scope, query: "synthetic", speaker: .all, cursor: cursor)
        _ = try await transport.locate(scope: SearchFixtureValues.scope, target: target, cursor: nil)
        let requests = server.requests
        XCTAssertEqual(requests.count, 3)
        guard requests.count == 3 else { return }
        for request in requests {
            XCTAssertEqual(request.method, "POST")
            XCTAssertEqual(request.headers["authorization"], "Bearer \(HistoryFixtureValues.token)")
            let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.body) as? [String: Any])
            let extra: Set<String> = request.path == "/ios04/history-search" ? ["query", "speaker", "cursor"] : ["target", "cursor"]
            XCTAssertEqual(Set(body.keys), Set(["bridge_id", "core_generation", "character_id", "conversation_id"]).union(extra))
            XCTAssertNil(body["operation"])
            XCTAssertNil(body["owner_id"])
        }
        let second = try XCTUnwrap(JSONSerialization.jsonObject(with: requests[1].body) as? [String: Any])
        let third = try XCTUnwrap(JSONSerialization.jsonObject(with: requests[2].body) as? [String: Any])
        XCTAssertEqual(second["query"] as? String, "synthetic")
        XCTAssertEqual(second["cursor"] as? NSDictionary, try JSONSerialization.jsonObject(with: cursor.opaqueJSON) as? NSDictionary)
        XCTAssertEqual(third["target"] as? NSDictionary, try JSONSerialization.jsonObject(with: target.opaqueJSON) as? NSDictionary)
    }

    func testTamperedTokensArePassedUnchangedAndSafeCapabilityErrorIsPreserved() async throws {
        for code in ["invalid_cursor", "unsupported_history_search"] {
            let errorData = try HistoryFixtureValues.data(["error": ["code": code]])
            let server = try HTTPFixture { _ in .init(status: 409, body: errorData) }
            let transport = CoreHistorySearchTransport(configuration: try HistoryFixtureValues.configuration(port: server.port))
            var raw = SearchFixtureValues.target(); raw["signature"] = String(repeating: "0", count: 64)
            let tampered = try CoreHistorySearchTarget(opaqueJSON: HistoryFixtureValues.data(raw))
            await fails(.server(status: 409, code: code)) {
                _ = try await transport.locate(scope: SearchFixtureValues.scope, target: tampered, cursor: nil)
            }
            let request = try XCTUnwrap(server.requests.first)
            let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.body) as? [String: Any])
            XCTAssertEqual(body["target"] as? NSDictionary, raw as NSDictionary)
            server.stop()
        }
    }

    func testRealHTTPRejectsWrongScopeAndNonLiteralEcho() async throws {
        var scope = SearchFixtureValues.searchEnvelope(SearchFixtureValues.rawSearch())
        scope["core_generation"] = "another-generation"
        let reply = SearchFixtureValues.searchEnvelope(SearchFixtureValues.rawSearch([55], query: "é", next: nil), query: "é")
        for (index, value) in [scope, reply].enumerated() {
            let data = try HistoryFixtureValues.data(value)
            let server = try HTTPFixture { _ in .init(body: data) }
            let transport = CoreHistorySearchTransport(configuration: try HistoryFixtureValues.configuration(port: server.port))
            let expected: CorePreviewError = index == 0 ? .server(status: 502, code: "core_identity_mismatch") : .invalidResponse
            await fails(expected) {
                _ = try await transport.search(scope: SearchFixtureValues.scope,
                                                query: index == 0 ? "synthetic" : "e\u{301}", speaker: .all, cursor: nil)
            }
            server.stop()
        }
    }

    func testSearchTransportRefusesRedirectAndStreamingOversize() async throws {
        let destination = try HTTPFixture { _ in .init(body: Data("{}".utf8)) }
        defer { destination.stop() }
        let redirect = try HTTPFixture { _ in
            .init(status: 302, body: Data("{}".utf8), headers: ["Location": "http://127.0.0.1:\(destination.port)/leak"])
        }
        defer { redirect.stop() }
        let transport = CoreHistorySearchTransport(configuration: try HistoryFixtureValues.configuration(port: redirect.port))
        await fails(.server(status: 302, code: "http_error")) {
            _ = try await transport.search(scope: SearchFixtureValues.scope, query: "synthetic", speaker: .all, cursor: nil)
        }
        XCTAssertTrue(destination.requests.isEmpty)
        let large = try HTTPFixture { _ in .init(body: Data(repeating: 65, count: 196_608), omitLength: true) }
        defer { large.stop() }
        let bounded = CoreHistorySearchTransport(configuration: try HistoryFixtureValues.configuration(port: large.port))
        await fails(.responseTooLarge) {
            _ = try await bounded.search(scope: SearchFixtureValues.scope, query: "synthetic", speaker: .all, cursor: nil)
        }
    }
}
