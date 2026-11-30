import Foundation
import XCTest
@testable import AetheriaPreview
#if canImport(Glibc)
import Glibc
#else
import Darwin
#endif

/// Real TCP HTTP fixture for URLSession, explicitly not a Core or Host substitute.
private final class HTTPFixture: @unchecked Sendable {
    struct Request {
        let method: String
        let path: String
        let headers: [String: String]
        let body: Data
    }
    struct Response {
        var status = 200
        var body = Data()
        var headers: [String: String] = [:]
        var mime = "application/json"
        var omitLength = false
        var declaredLength: Int?
        var drop = false
    }
    private let listener: Int32
    private let lock = NSLock()
    private let group = DispatchGroup()
    private let handler: (Request) -> Response
    private var stopped = false
    private var received: [Request] = []
    let port: Int

    init(handler: @escaping (Request) -> Response) throws {
        self.handler = handler
        #if canImport(Glibc)
        listener = socket(AF_INET, Int32(SOCK_STREAM.rawValue), 0)
        #else
        listener = socket(AF_INET, SOCK_STREAM, 0)
        #endif
        guard listener >= 0 else { throw NSError(domain: NSPOSIXErrorDomain, code: Int(errno)) }
        let socketID = listener
        var reuse: Int32 = 1
        _ = setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))
        var address = sockaddr_in()
        #if !canImport(Glibc)
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        #endif
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = 0
        address.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))
        let bound = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(socketID, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bound == 0, listen(listener, 8) == 0 else {
            let error = errno; close(listener)
            throw NSError(domain: NSPOSIXErrorDomain, code: Int(error))
        }
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        let located = withUnsafeMutablePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(socketID, $0, &length) }
        }
        guard located == 0 else {
            let error = errno; close(listener)
            throw NSError(domain: NSPOSIXErrorDomain, code: Int(error))
        }
        port = Int(UInt16(bigEndian: address.sin_port))
        group.enter()
        DispatchQueue.global(qos: .utility).async { [self] in
            defer { group.leave() }
            serve()
        }
    }

    var requests: [Request] {
        lock.lock(); defer { lock.unlock() }
        return received
    }

    func stop() {
        lock.lock()
        guard !stopped else { lock.unlock(); return }
        stopped = true
        lock.unlock()
        _ = shutdown(listener, Int32(SHUT_RDWR))
        close(listener)
        _ = group.wait(timeout: .now() + 2)
    }

    private func serve() {
        while true {
            let client = accept(listener, nil, nil)
            guard client >= 0 else { return }
            handle(client)
            close(client)
        }
    }

    private func handle(_ client: Int32) {
        #if !canImport(Glibc)
        var noPipe: Int32 = 1
        _ = setsockopt(client, SOL_SOCKET, SO_NOSIGPIPE, &noPipe, socklen_t(MemoryLayout<Int32>.size))
        #endif
        var timeout = timeval(tv_sec: 2, tv_usec: 0)
        _ = setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        var incoming = Data()
        let boundary = Data("\r\n\r\n".utf8)
        var buffer = [UInt8](repeating: 0, count: 8_192)
        while incoming.range(of: boundary) == nil && incoming.count <= 32_768 {
            let count = recv(client, &buffer, buffer.count, 0)
            guard count > 0 else { return }
            incoming.append(contentsOf: buffer.prefix(count))
        }
        guard let range = incoming.range(of: boundary),
              let header = String(data: incoming[..<range.lowerBound], encoding: .utf8) else { return }
        let lines = header.components(separatedBy: "\r\n")
        let first = lines[0].split(separator: " ")
        guard first.count >= 2 else { return }
        var headers: [String: String] = [:]
        for line in lines.dropFirst() {
            guard let colon = line.firstIndex(of: ":") else { continue }
            headers[String(line[..<colon]).lowercased()] = line[line.index(after: colon)...]
                .trimmingCharacters(in: .whitespaces)
        }
        let expectedBody = Int(headers["content-length"] ?? "0") ?? 0
        guard (0...32_768).contains(expectedBody) else { return }
        var body = Data(incoming[range.upperBound...])
        while body.count < expectedBody {
            let count = recv(client, &buffer, buffer.count, 0)
            guard count > 0 else { return }
            body.append(contentsOf: buffer.prefix(count))
        }
        let request = Request(method: String(first[0]), path: String(first[1]), headers: headers, body: body)
        lock.lock(); received.append(request); lock.unlock()
        let response = handler(request)
        guard !response.drop else { return }
        var text = "HTTP/1.1 \(response.status) Fixture\r\nContent-Type: \(response.mime)\r\nConnection: close\r\n"
        if !response.omitLength { text += "Content-Length: \(response.declaredLength ?? response.body.count)\r\n" }
        for (name, value) in response.headers { text += "\(name): \(value)\r\n" }
        text += "\r\n"
        guard write(Data(text.utf8), to: client) else { return }
        _ = write(response.body, to: client)
    }

    private func write(_ data: Data, to client: Int32) -> Bool {
        data.withUnsafeBytes { raw in
            guard let start = raw.baseAddress else { return true }
            var offset = 0
            while offset < data.count {
                #if canImport(Glibc)
                let count = Glibc.send(client, start.advanced(by: offset), min(8_192, data.count - offset), Int32(MSG_NOSIGNAL))
                #else
                let count = Darwin.send(client, start.advanced(by: offset), min(8_192, data.count - offset), 0)
                #endif
                guard count > 0 else { return false }
                offset += count
            }
            return true
        }
    }
}

final class CorePreviewTransportTests: XCTestCase {
    private let bridgeID = String(repeating: "1", count: 32)
    private let token = "synthetic_token_for_ios04_fixture_only_123456"

    private func fixtures() throws -> [String: Any] {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "core-preview", withExtension: "json", subdirectory: "Fixtures"))
        return try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
    }
    private func encoded(_ object: Any) throws -> Data { try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]) }
    private func transport(_ server: HTTPFixture) throws -> CorePreviewTransport {
        CorePreviewTransport(configuration: try .init(baseURL: URL(string: "http://127.0.0.1:\(server.port)")!,
                                                     token: token, bridgeID: bridgeID))
    }
    private func fails(_ expected: CorePreviewError, _ operation: () async throws -> Void,
                       file: StaticString = #filePath, line: UInt = #line) async {
        do { try await operation(); XCTFail("Expected \(expected)", file: file, line: line) }
        catch { XCTAssertEqual(error as? CorePreviewError, expected, file: file, line: line) }
    }

    func testSharedPrivateFixturesDecodeAndDoNotInventCancellationIdentity() throws {
        let fixtures = try fixtures()
        let config = try CorePreviewConfiguration(base64Encoded: encoded(try XCTUnwrap(fixtures["configuration"])).base64EncodedString())
        XCTAssertEqual(config.bridgeID, bridgeID)
        let session = try CorePreviewWire.decode(encoded(try XCTUnwrap(fixtures["session"])), kind: .session, bridgeID: bridgeID)
        XCTAssertEqual(session.displayName, "IOS-04 Synthetic")
        let running = try CorePreviewWire.decode(encoded(try XCTUnwrap(fixtures["running"])), kind: .operation, bridgeID: bridgeID)
        let completed = try CorePreviewWire.decode(encoded(try XCTUnwrap(fixtures["completed"])), kind: .operation, bridgeID: bridgeID)
        let cancelled = try CorePreviewWire.decode(encoded(try XCTUnwrap(fixtures["cancelled"])), kind: .cancellation, bridgeID: bridgeID)
        XCTAssertEqual(running.prefix?.text, "mock")
        XCTAssertNil(running.operation?.response)
        XCTAssertEqual(completed.operation?.response, "mock reply")
        XCTAssertEqual(cancelled.accepted, true)
        XCTAssertEqual(cancelled.operation?.id, running.operation?.id)
        XCTAssertEqual(cancelled.operation?.turnState, "cancelled")
    }

    func testConfigurationRejectsUntrustedOriginAndTokenInjection() throws {
        let invalid = ["http://localhost:43127", "https://127.0.0.1:43127", "http://127.0.0.2:43127",
                       "http://127.0.0.1", "http://127.0.0.1:0", "http://127.0.0.1:43127/",
                       "http://user@127.0.0.1:43127", "http://127.0.0.1:43127?token=x",
                       "http://127.0.0.1:43127#fragment", "http://example.com:43127"]
        for address in invalid {
            let object = ["base_url": address, "token": token, "bridge_id": bridgeID]
            XCTAssertThrowsError(try CorePreviewConfiguration(base64Encoded: encoded(object).base64EncodedString()), address)
        }
        XCTAssertThrowsError(try CorePreviewConfiguration(baseURL: URL(string: "http://127.0.0.1:43127")!,
                                                          token: token + "\r\nX: value", bridgeID: bridgeID))
        XCTAssertThrowsError(try CorePreviewConfiguration(base64Encoded: "not-base64"))
    }

    func testRequiredNullableFieldsAndTypedFieldsAreValidated() throws {
        let fixtures = try fixtures()
        let base = try XCTUnwrap(fixtures["running"] as? [String: Any])
        var variants: [[String: Any]] = []
        var missing = base
        var operation = try XCTUnwrap(base["operation"] as? [String: Any])
        operation.removeValue(forKey: "response")
        missing["operation"] = operation
        variants.append(missing)
        var wrong = base; wrong["protocol"] = true; variants.append(wrong)
        wrong = base; wrong["prefix"] = ["text": "body", "cursor": -1]; variants.append(wrong)
        wrong = base; wrong["prefix"] = ["text": "body", "cursor": true]; variants.append(wrong)
        wrong = base; wrong.removeValue(forKey: "prefix"); variants.append(wrong)
        wrong = base; wrong["bridge_id"] = "other-bridge"; variants.append(wrong)
        wrong = base; wrong["extra"] = "not this private protocol"; variants.append(wrong)
        for value in variants {
            XCTAssertThrowsError(try CorePreviewWire.decode(encoded(value), kind: .operation, bridgeID: bridgeID))
        }
    }

    func testRealURLSessionUsesBearerHeaderAndOriginalScopedRequest() async throws {
        let fixtures = try fixtures()
        let running = try encoded(try XCTUnwrap(fixtures["running"]))
        let server = try HTTPFixture { _ in .init(body: running) }
        defer { server.stop() }
        let scope = try CorePreviewWire.decode(encoded(try XCTUnwrap(fixtures["session"])), kind: .session, bridgeID: bridgeID).scope
        let operation = "66666666-6666-4666-8666-666666666666"
        let reply = try await transport(server).submit(scope: scope, operationID: operation, text: "  原文\n")
        XCTAssertEqual(reply.operation?.id, operation)
        let request = try XCTUnwrap(server.requests.first)
        XCTAssertEqual(server.requests.count, 1)
        XCTAssertEqual(request.method, "POST")
        XCTAssertEqual(request.path, "/ios04/submit")
        XCTAssertEqual(request.headers["authorization"], "Bearer \(token)")
        XCTAssertEqual(request.headers["content-type"], "application/json")
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.body) as? [String: String])
        XCTAssertEqual(body["operation"], operation)
        XCTAssertEqual(body["text"], "  原文\n")
        XCTAssertEqual(body["character_id"], scope.characterID)
        XCTAssertEqual(body["conversation_id"], scope.conversationID)
        XCTAssertNil(body["token"])
    }

    func testRedirectIsNotFollowedAndBearerTokenDoesNotReachTarget() async throws {
        let target = try HTTPFixture { _ in .init(body: Data("{}".utf8)) }
        defer { target.stop() }
        let source = try HTTPFixture { _ in
            .init(status: 302, body: Data("{}".utf8), headers: ["Location": "http://127.0.0.1:\(target.port)/leak"])
        }
        defer { source.stop() }
        await fails(.server(status: 302, code: "http_error")) { _ = try await self.transport(source).session() }
        XCTAssertEqual(source.requests.count, 1)
        XCTAssertTrue(target.requests.isEmpty)
    }

    func testDeclaredAndUndeclaredResponseLimitsAreEnforcedDuringDownload() async throws {
        for declared in [false, true] {
            let server = try HTTPFixture { _ in
                .init(body: Data(repeating: 65, count: CorePreviewWire.maximumBytes + 65_536),
                      omitLength: !declared)
            }
            await fails(.responseTooLarge) { _ = try await self.transport(server).session() }
            server.stop()
        }
    }

    func testWrongContentTypeAndMalformedJSONAreRejected() async throws {
        for response in [HTTPFixture.Response(body: Data("{}".utf8), mime: "text/plain"),
                         HTTPFixture.Response(body: Data("not-json".utf8))] {
            let server = try HTTPFixture { _ in response }
            await fails(.invalidResponse) { _ = try await self.transport(server).session() }
            server.stop()
        }
    }

    func testRealHTTPErrorPreservesSafeCodeWithoutPretendingSuccess() async throws {
        let body = try encoded(try XCTUnwrap(fixtures()["error"]))
        let server = try HTTPFixture { _ in .init(status: 409, body: body) }
        defer { server.stop() }
        await fails(.server(status: 409, code: "stale_core")) { _ = try await self.transport(server).session() }
        XCTAssertEqual(server.requests.count, 1)
        // An unexpected response must not reflect arbitrary error text or a
        // credential-shaped string into the UI/diagnostic error code.
        let reflected = try encoded(["error": ["code": token]])
        let untrusted = try HTTPFixture { _ in .init(status: 503, body: reflected) }
        defer { untrusted.stop() }
        await fails(.server(status: 503, code: "http_error")) { _ = try await self.transport(untrusted).session() }
    }

    func testLostHTTPSubmitResponseDoesNotRetryTheRequest() async throws {
        let server = try HTTPFixture { _ in .init(drop: true) }
        defer { server.stop() }
        let scope = try CorePreviewWire.decode(encoded(try XCTUnwrap(fixtures()["session"])), kind: .session, bridgeID: bridgeID).scope
        await fails(.transport) {
            _ = try await self.transport(server).submit(scope: scope, operationID: "one-submission", text: "original")
        }
        XCTAssertEqual(server.requests.count, 1)
    }

    func testCancelledRealRequestReturnsWithoutWaitingForResponse() async throws {
        let body = try encoded(try XCTUnwrap(fixtures()["session"]))
        let server = try HTTPFixture { _ in
            Thread.sleep(forTimeInterval: 0.15)
            return .init(body: body)
        }
        defer { server.stop() }
        let transport = try transport(server)
        let task = Task { try await transport.session() }
        for _ in 0..<100 {
            if !server.requests.isEmpty { break }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTAssertEqual(server.requests.count, 1)
        task.cancel()
        do { _ = try await task.value; XCTFail("Expected cancellation") }
        catch { XCTAssertTrue(error is CancellationError) }
    }
}
