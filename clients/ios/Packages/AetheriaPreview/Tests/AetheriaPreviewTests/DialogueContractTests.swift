import Foundation
import XCTest
@testable import AetheriaPreview

final class DialogueContractTests: XCTestCase {
    private typealias Contracts = DialoguePreviewContracts

    func testSubmissionBodiesUseSharedCurrentDraftFixtures() throws {
        try checkREST("submit", as: Contracts.SubmitBody.self)
    }

    func testAcceptedAndQueuedAreSeparateFromCompletion() throws {
        try checkREST("accepted", as: Contracts.Accepted.self)
        let accepted: Contracts.Accepted = try decodeFixture("accepted-is-not-completed", as: Contracts.Accepted.self)
        XCTAssertEqual(accepted.status, .accepted)
    }

    func testCancellationBodyRejectsHeaderIdentityAndInvalidGeneration() throws {
        try checkREST("cancel", as: Contracts.CancelBody.self)
        let body = try Contracts.CancelBody(expectedGeneration: 7, reason: "用户停止")
        let encoded = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as? [String: Any])
        XCTAssertEqual(Set(encoded.keys), ["expected_generation", "reason"])
        XCTAssertNil(encoded["request_id"])
    }

    func testCancellationOperationsRetainAllIndependentStates() throws {
        try checkREST("operation", as: Contracts.Operation.self)
        let accepted = try decodeFixture("operation-accepted", as: Contracts.Operation.self)
        let unknown = try decodeFixture("operation-unknown", as: Contracts.Operation.self)
        XCTAssertEqual(accepted.status, .accepted)
        XCTAssertEqual(unknown.status, .unknown)
        XCTAssertNotEqual(accepted.status, .completed)
    }

    func testMessagesDecodeMetadataWithoutInventingMissingBody() throws {
        try checkREST("message", as: Contracts.Message.self)
        let message = try decodeFixture("message-without-content", as: Contracts.Message.self)
        XCTAssertEqual(message.contentStatus, .committed)
        XCTAssertNil(message.content)
    }

    func testTurnSnapshotKeepsFutureStatusAndDoesNotRequireMessages() throws {
        try checkREST("turn", as: Contracts.TurnSnapshot.self)
        let unknown = try decodeFixture("turn-unknown-string-preserved", as: Contracts.TurnSnapshot.self)
        XCTAssertEqual(unknown.status, "future-host-state")
        XCTAssertNil(unknown.messages)
    }

    func testProposedDeltaCandidateRejectsBooleanAndFractionalSequence() throws {
        try checkStream("message.delta", as: Contracts.Delta.self)
    }

    func testProposedCompletionCandidateCarriesOnlyAHint() throws {
        try checkStream("turn.completed", as: Contracts.CompletedHint.self)
    }

    func testRequestBoundsCountUnicodeScalarsInsteadOfGraphemeClusters() throws {
        let combining = String(repeating: "e\u{0301}", count: 80)
        XCTAssertEqual(combining.count, 80)
        XCTAssertEqual(combining.unicodeScalars.count, 160)
        XCTAssertNoThrow(try Contracts.CancelBody(expectedGeneration: 0, reason: combining))
        XCTAssertThrowsError(try Contracts.CancelBody(expectedGeneration: 0, reason: combining + "e"))
        XCTAssertNoThrow(try Contracts.SubmitBody(text: String(repeating: "界", count: 20_000), clientDeviceID: "mock"))
        XCTAssertThrowsError(try Contracts.SubmitBody(text: String(repeating: "界", count: 20_001), clientDeviceID: "mock"))
        XCTAssertThrowsError(try Contracts.SubmitBody(text: "mock", clientDeviceID: "mock", expectedGeneration: -1))
    }

    private func checkREST<T: Decodable>(_ shape: String, as type: T.Type) throws {
        let cases = try entries("rest").filter { $0["shape"] as? String == shape }
        try check(cases, as: type)
    }

    private func checkStream<T: Decodable>(_ kind: String, as type: T.Type) throws {
        let cases = try entries("stream_candidates").filter { $0["kind"] as? String == kind }
        try check(cases, as: type)
    }

    private func check<T: Decodable>(_ cases: [[String: Any]], as type: T.Type) throws {
        XCTAssertFalse(cases.isEmpty)
        XCTAssertTrue(cases.contains { $0["valid"] as? Bool == true })
        XCTAssertTrue(cases.contains { $0["valid"] as? Bool == false })
        for item in cases {
            let name = try XCTUnwrap(item["name"] as? String)
            let valid = try XCTUnwrap(item["valid"] as? Bool)
            let data = try JSONSerialization.data(withJSONObject: XCTUnwrap(item["payload"]))
            if valid {
                XCTAssertNoThrow(try JSONDecoder().decode(type, from: data), name)
            } else {
                XCTAssertThrowsError(try JSONDecoder().decode(type, from: data), name)
            }
        }
    }

    private func decodeFixture<T: Decodable>(_ name: String, as type: T.Type) throws -> T {
        let item = try XCTUnwrap(entries("rest").first { $0["name"] as? String == name })
        return try JSONDecoder().decode(type, from: JSONSerialization.data(withJSONObject: XCTUnwrap(item["payload"])))
    }

    private func entries(_ key: String) throws -> [[String: Any]] {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "dialogue-contracts", withExtension: "json", subdirectory: "Fixtures"))
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
        XCTAssertEqual(object["format_version"] as? Int, 1)
        return try XCTUnwrap(object[key] as? [[String: Any]])
    }
}
