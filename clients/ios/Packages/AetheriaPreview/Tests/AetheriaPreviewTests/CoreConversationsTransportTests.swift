import Foundation
import XCTest
@testable import AetheriaPreview

enum ConversationsFixtureValues {
    static let scope = HistoryFixtureValues.scope
    static let token = HistoryFixtureValues.token

    static func data(_ value: Any) throws -> Data { try HistoryFixtureValues.data(value) }
    static func configuration(port: Int = 43127) throws -> CorePreviewConfiguration {
        try HistoryFixtureValues.configuration(port: port)
    }
    static func identifier(_ number: Int) -> String { String(format: "conversation-%03d", number) }
    static func cursor(after: Int, permission: Int = 1, scope: CorePreviewScope = ConversationsFixtureValues.scope) -> [String: Any] {
        ["owner_id": scope.ownerID, "character_id": scope.characterID,
         "permission_version": permission, "filter_state": "active", "after": identifier(after)]
    }
    static func rawPage(_ numbers: [Int] = Array(1...16), continuation: Bool = true,
                        permission: Int = 1, parentState: String = "active") -> [String: Any] {
        let rows = numbers.map { value -> [String: Any] in
            ["conversation_id": identifier(value), "number": value, "state": "active", "version": 1,
             "created_at": 1_700_000_000_000 + value, "title": value % 2 == 0 ? "相同标题" as Any : NSNull(),
             "metadata_revision": 1]
        }
        return ["parent": ["display_name": "Synthetic Character", "state": parentState,
                            "permission_version": permission], "items": rows,
                "next_cursor": continuation && !numbers.isEmpty ? cursor(after: numbers.last!, permission: permission) : NSNull()]
    }
    static func envelope(_ page: Any, scope: CorePreviewScope = ConversationsFixtureValues.scope) -> [String: Any] {
        HistoryFixtureValues.envelope(page, field: "conversations", scope: scope)
    }
    static func page(_ numbers: [Int] = Array(1...16), continuation: Bool = true,
                     cursor: CoreConversationsCursor? = nil, scope: CorePreviewScope = ConversationsFixtureValues.scope,
                     permission: Int = 1, parentState: String = "active") throws -> CoreConversationsPageEnvelope {
        try CoreConversationsWire.decodePage(data(envelope(rawPage(numbers, continuation: continuation,
                                                                  permission: permission, parentState: parentState), scope: scope)),
                                            scope: scope, cursor: cursor)
    }
    static func selected(_ conversation: String, generation: String = ConversationsFixtureValues.scope.coreGeneration) -> CorePreviewScope {
        .init(bridgeID: scope.bridgeID, coreGeneration: generation, ownerID: scope.ownerID,
              characterID: scope.characterID, conversationID: conversation)
    }
    static func session(_ scope: CorePreviewScope = ConversationsFixtureValues.scope) -> [String: Any] {
        ["protocol": 1, "bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
         "owner_id": scope.ownerID, "character_id": scope.characterID, "conversation_id": scope.conversationID,
         "display_name": "Synthetic Character"]
    }
}

final class CoreConversationsTransportTests: XCTestCase {
    private func decode(_ page: [String: Any], cursor: CoreConversationsCursor? = nil) throws -> CoreConversationsPageEnvelope {
        try CoreConversationsWire.decodePage(ConversationsFixtureValues.data(ConversationsFixtureValues.envelope(page)),
                                            scope: ConversationsFixtureValues.scope, cursor: cursor)
    }

    private func fails(_ expected: CorePreviewError, _ operation: () async throws -> Void,
                       file: StaticString = #filePath, line: UInt = #line) async {
        do { try await operation(); XCTFail("Expected \(expected)", file: file, line: line) }
        catch { XCTAssertEqual(error as? CorePreviewError, expected, file: file, line: line) }
    }

    func testActivePageRetainsSameTitlesStableIDsRequiredNullsAndActualCursor() throws {
        let raw = ConversationsFixtureValues.rawPage()
        let page = try decode(raw).page
        XCTAssertEqual(page.items.count, 16)
        XCTAssertEqual(page.items[1].title, page.items[3].title)
        XCTAssertNotEqual(page.items[1].id, page.items[3].id)
        XCTAssertEqual(page.items[0].displayTitle, "会话 1")
        XCTAssertEqual(page.items[1].displayTitle, "相同标题")
        XCTAssertEqual(try JSONSerialization.jsonObject(with: JSONEncoder().encode(page)) as? NSDictionary,
                       raw as NSDictionary)
        let cursor = try XCTUnwrap(page.nextCursor)
        XCTAssertEqual(try CoreConversationsCursor(opaqueJSON: JSONEncoder().encode(cursor)), cursor)
        XCTAssertEqual(cursor.after, "conversation-016")
    }

    func testEnvelopeAndPageFieldSetsAndFullScopeAreStrict() throws {
        let base = ConversationsFixtureValues.envelope(ConversationsFixtureValues.rawPage())
        for field in ["bridge_id", "core_generation", "owner_id", "character_id", "conversation_id"] {
            var object = base
            object[field] = "other"
            XCTAssertThrowsError(try CoreConversationsWire.decodePage(ConversationsFixtureValues.data(object),
                                                                      scope: ConversationsFixtureValues.scope, cursor: nil), field)
        }
        for field in ["protocol", "conversations", "owner_id"] {
            var object = base; object.removeValue(forKey: field)
            XCTAssertThrowsError(try CoreConversationsWire.decodePage(ConversationsFixtureValues.data(object),
                                                                      scope: ConversationsFixtureValues.scope, cursor: nil), field)
        }
        var extra = base; extra["operation"] = NSNull()
        XCTAssertThrowsError(try CoreConversationsWire.decodePage(ConversationsFixtureValues.data(extra),
                                                                  scope: ConversationsFixtureValues.scope, cursor: nil))
        for field in ["parent", "items", "next_cursor"] {
            var object = ConversationsFixtureValues.rawPage(); object.removeValue(forKey: field)
            XCTAssertThrowsError(try decode(object), field)
        }
        var page = ConversationsFixtureValues.rawPage()
        var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
        rows[0].removeValue(forKey: "title"); page["items"] = rows
        XCTAssertThrowsError(try decode(page))
    }

    func testIntegersRejectBooleansFractionsNegativeValuesStringsAndOverflow() throws {
        let invalid: [Any] = [true, 1.5, 0, -1, "1", NSNull(), NSNumber(value: UInt64.max)]
        for value in invalid {
            var page = ConversationsFixtureValues.rawPage()
            var parent = try XCTUnwrap(page["parent"] as? [String: Any])
            parent["permission_version"] = value; page["parent"] = parent
            XCTAssertThrowsError(try decode(page))
            for field in ["number", "version", "created_at", "metadata_revision"] {
                page = ConversationsFixtureValues.rawPage()
                var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
                rows[0][field] = value; page["items"] = rows
                XCTAssertThrowsError(try decode(page), field)
            }
        }
        var envelope = ConversationsFixtureValues.envelope(ConversationsFixtureValues.rawPage())
        envelope["protocol"] = true
        XCTAssertThrowsError(try CoreConversationsWire.decodePage(ConversationsFixtureValues.data(envelope),
                                                                  scope: ConversationsFixtureValues.scope, cursor: nil))
    }

    func testRowsAreActiveUniqueInIDOrderAndBoundedToSixteen() throws {
        for numbers in [Array(1...17), [1, 1], [3, 2]] {
            XCTAssertThrowsError(try decode(ConversationsFixtureValues.rawPage(numbers, continuation: false)))
        }
        for field in ["conversation_id", "number", "state"] {
            var page = ConversationsFixtureValues.rawPage()
            var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
            switch field {
            case "conversation_id": rows[0][field] = "contains/slash"
            case "number": rows[1][field] = 1
            default: rows[0][field] = "archived"
            }
            page["items"] = rows
            XCTAssertThrowsError(try decode(page), field)
        }
        XCTAssertEqual(try decode(ConversationsFixtureValues.rawPage(parentState: "archived")).page.parent.state, "archived")
    }

    func testTitlesUseCoreUnicodeScalarLimitAndRejectUnnormalizedControls() throws {
        for invalid in ["", "  title", "title　", "a\nb", "a\u{0085}b", "a\u{2028}b",
                        String(repeating: "🌊", count: 81), String(repeating: "e\u{0301}", count: 41)] {
            var page = ConversationsFixtureValues.rawPage()
            var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
            rows[0]["title"] = invalid; page["items"] = rows
            XCTAssertThrowsError(try decode(page), invalid)
        }
        var page = ConversationsFixtureValues.rawPage()
        var rows = try XCTUnwrap(page["items"] as? [[String: Any]])
        rows[0]["title"] = String(repeating: "🌊", count: 80); page["items"] = rows
        XCTAssertEqual(try decode(page).page.items[0].title?.unicodeScalars.count, 80)
    }

    func testCursorMustMatchScopePermissionLastIDAndAdvanceStrictly() throws {
        let first = try ConversationsFixtureValues.page()
        let cursor = try XCTUnwrap(first.page.nextCursor)
        for field in ["owner_id", "character_id", "permission_version", "filter_state", "after"] {
            var page = ConversationsFixtureValues.rawPage()
            var issued = try XCTUnwrap(page["next_cursor"] as? [String: Any])
            switch field {
            case "permission_version": issued[field] = 2
            case "filter_state": issued[field] = "archived"
            case "after": issued[field] = "conversation-015"
            default: issued[field] = "other"
            }
            page["next_cursor"] = issued
            XCTAssertThrowsError(try decode(page), field)
        }
        XCTAssertThrowsError(try decode(ConversationsFixtureValues.rawPage([1], continuation: true)))
        XCTAssertThrowsError(try decode(ConversationsFixtureValues.rawPage(), cursor: cursor))
        XCTAssertThrowsError(try decode(ConversationsFixtureValues.rawPage(Array(17...32), permission: 2), cursor: cursor))
        XCTAssertEqual(try ConversationsFixtureValues.page(Array(17...32), cursor: cursor).page.items.first?.number, 17)
        var raw = try CoreHistoryWire.object(cursor.opaqueJSON); raw["permission_version"] = true
        XCTAssertThrowsError(try CoreConversationsCursor(opaqueJSON: ConversationsFixtureValues.data(raw)))
        raw = try CoreHistoryWire.object(cursor.opaqueJSON)
        raw["after"] = String(repeating: "a", count: 64)
        XCTAssertEqual(try CoreConversationsCursor(opaqueJSON: ConversationsFixtureValues.data(raw)).after.utf8.count, 64)
        raw["after"] = String(repeating: "a", count: 65)
        XCTAssertThrowsError(try CoreConversationsCursor(opaqueJSON: ConversationsFixtureValues.data(raw)))
    }

    func testLiveDirectoryMayEndEmptyAfterConcurrentChangesWithoutInventingSnapshot() throws {
        let cursor = try XCTUnwrap(ConversationsFixtureValues.page().page.nextCursor)
        let firstEmpty = try ConversationsFixtureValues.page([], continuation: false)
        XCTAssertTrue(firstEmpty.page.items.isEmpty)
        let end = try ConversationsFixtureValues.page([], continuation: false, cursor: cursor)
        XCTAssertTrue(end.page.items.isEmpty)
        XCTAssertNil(end.page.nextCursor)
        var raw = ConversationsFixtureValues.rawPage([], continuation: false)
        raw["next_cursor"] = ConversationsFixtureValues.cursor(after: 16)
        XCTAssertThrowsError(try decode(raw, cursor: cursor))
    }

    func testRealHTTPUsesReadOnlyExactScopeAndUnchangedContinuation() async throws {
        let first = try ConversationsFixtureValues.page()
        let cursor = try XCTUnwrap(first.page.nextCursor)
        let firstData = try ConversationsFixtureValues.data(ConversationsFixtureValues.envelope(ConversationsFixtureValues.rawPage()))
        let secondData = try ConversationsFixtureValues.data(ConversationsFixtureValues.envelope(
            ConversationsFixtureValues.rawPage(Array(17...20), continuation: false)))
        let server = try HTTPFixture { request in
            let body = try? JSONSerialization.jsonObject(with: request.body) as? [String: Any]
            return .init(body: body?["cursor"] is NSNull ? firstData : secondData)
        }
        defer { server.stop() }
        let transport = CoreConversationsTransport(configuration: try ConversationsFixtureValues.configuration(port: server.port))
        _ = try await transport.page(scope: ConversationsFixtureValues.scope, cursor: nil)
        let second = try await transport.page(scope: ConversationsFixtureValues.scope, cursor: cursor)
        XCTAssertEqual(second.page.items.count, 4)
        XCTAssertEqual(server.requests.count, 2)
        for request in server.requests {
            XCTAssertEqual(request.method, "POST")
            XCTAssertEqual(request.path, "/ios07/conversations")
            XCTAssertEqual(request.headers["authorization"], "Bearer \(ConversationsFixtureValues.token)")
            let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.body) as? [String: Any])
            XCTAssertEqual(Set(body.keys), ["bridge_id", "core_generation", "character_id", "conversation_id", "cursor"])
            XCTAssertEqual(body["conversation_id"] as? String, ConversationsFixtureValues.scope.conversationID)
        }
        let secondBody = try XCTUnwrap(JSONSerialization.jsonObject(with: server.requests[1].body) as? [String: Any])
        XCTAssertEqual(secondBody["cursor"] as? NSDictionary, try JSONSerialization.jsonObject(with: cursor.opaqueJSON) as? NSDictionary)
    }

    func testSelectedSessionUsesExplicitPostAndAllowsOnlyGenerationToChange() async throws {
        let selected = ConversationsFixtureValues.selected("conversation-002", generation: "new-core-generation")
        let selectedData = try ConversationsFixtureValues.data(ConversationsFixtureValues.session(selected))
        let defaultData = try ConversationsFixtureValues.data(ConversationsFixtureValues.session())
        let server = try HTTPFixture { request in .init(body: request.path == "/ios07/session" ? selectedData : defaultData) }
        defer { server.stop() }
        let configuration = try ConversationsFixtureValues.configuration(port: server.port)
        _ = try await CorePreviewTransport(configuration: configuration).session()
        let target = CoreConversationTarget(scope: ConversationsFixtureValues.scope, conversationID: "conversation-002")
        let reply = try await CorePreviewTransport(configuration: configuration, conversation: target).session()
        XCTAssertEqual(reply.scope, selected)
        XCTAssertEqual(server.requests[0].method, "GET")
        XCTAssertEqual(server.requests[0].path, "/ios04/session")
        XCTAssertEqual(server.requests[1].method, "POST")
        XCTAssertEqual(server.requests[1].path, "/ios07/session")
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: server.requests[1].body) as? [String: String])
        XCTAssertEqual(body, ["bridge_id": target.scope.bridgeID, "character_id": target.scope.characterID,
                              "conversation_id": target.conversationID])
    }

    func testSelectedSessionRejectsChangedAuthorityAndCannotSendForAnotherTarget() async throws {
        let target = CoreConversationTarget(scope: ConversationsFixtureValues.scope, conversationID: "conversation-002")
        for field in ["bridge_id", "owner_id", "character_id", "conversation_id"] {
            var body = ConversationsFixtureValues.session(target.scope); body[field] = "other"
            let data = try ConversationsFixtureValues.data(body)
            let server = try HTTPFixture { _ in .init(body: data) }
            let transport = CorePreviewTransport(configuration: try ConversationsFixtureValues.configuration(port: server.port),
                                                 conversation: target)
            await fails(.invalidResponse) { _ = try await transport.session() }
            let count = server.requests.count
            await fails(.invalidResponse) {
                _ = try await transport.submit(scope: ConversationsFixtureValues.scope, operationID: "operation", text: "kept")
            }
            XCTAssertEqual(server.requests.count, count)
            server.stop()
        }
    }

    func testTransportPreservesCapabilityFailureAndRefusesRedirectTokenForwarding() async throws {
        let error = try ConversationsFixtureValues.data(["error": ["code": "unsupported_conversation_manager"]])
        let unsupported = try HTTPFixture { _ in .init(status: 409, body: error) }
        defer { unsupported.stop() }
        let transport = CoreConversationsTransport(configuration: try ConversationsFixtureValues.configuration(port: unsupported.port))
        await fails(.server(status: 409, code: "unsupported_conversation_manager")) {
            _ = try await transport.page(scope: ConversationsFixtureValues.scope, cursor: nil)
        }
        let destination = try HTTPFixture { _ in .init(body: Data("{}".utf8)) }
        defer { destination.stop() }
        let source = try HTTPFixture { _ in
            .init(status: 302, body: Data("{}".utf8), headers: ["Location": "http://127.0.0.1:\(destination.port)/leak"])
        }
        defer { source.stop() }
        let redirected = CoreConversationsTransport(configuration: try ConversationsFixtureValues.configuration(port: source.port))
        await fails(.server(status: 302, code: "http_error")) {
            _ = try await redirected.page(scope: ConversationsFixtureValues.scope, cursor: nil)
        }
        XCTAssertTrue(destination.requests.isEmpty)
    }

    func testTransportRejectsStreamedOversizeAndWrongGeneration() async throws {
        let oversized = try HTTPFixture { _ in .init(body: Data(repeating: 65, count: 196_608), omitLength: true) }
        defer { oversized.stop() }
        let transport = CoreConversationsTransport(configuration: try ConversationsFixtureValues.configuration(port: oversized.port))
        await fails(.responseTooLarge) { _ = try await transport.page(scope: ConversationsFixtureValues.scope, cursor: nil) }
        var wrong = ConversationsFixtureValues.envelope(ConversationsFixtureValues.rawPage())
        wrong["core_generation"] = "old-generation"
        let data = try ConversationsFixtureValues.data(wrong)
        let server = try HTTPFixture { _ in .init(body: data) }
        defer { server.stop() }
        let stale = CoreConversationsTransport(configuration: try ConversationsFixtureValues.configuration(port: server.port))
        await fails(.invalidResponse) { _ = try await stale.page(scope: ConversationsFixtureValues.scope, cursor: nil) }
    }
}
