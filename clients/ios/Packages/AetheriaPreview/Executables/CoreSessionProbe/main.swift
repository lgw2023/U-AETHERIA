import AetheriaPreview
import Foundation
#if canImport(Glibc)
import Glibc
#else
import Darwin
#endif

/// Exercises the production development client against separately running Core
/// processes. The Python runner owns their lifetimes and audits SQLite afterward.
@main
struct CoreSessionProbe {
    struct Failure: Error, CustomStringConvertible {
        let description: String
        init(_ message: String) { description = message }
    }

    @MainActor
    static func require(_ condition: @autoclosure () -> Bool, _ label: String) throws {
        if !condition() { throw Failure(label) }
    }

    @MainActor
    static func wait(_ label: String, until condition: () -> Bool) async throws {
        let deadline = Date().addingTimeInterval(12)
        while !condition() {
            if Date() >= deadline { throw Failure("Timed out: " + label) }
            try await Task.sleep(nanoseconds: 25_000_000)
        }
    }

    @MainActor
    static func connected(_ configuration: CorePreviewConfiguration) async throws -> CorePreviewClient {
        let client = CorePreviewClient(configuration: configuration)
        client.connect()
        try await wait("Core bootstrap") { client.state.connection == .online }
        return client
    }

    @MainActor
    static func record(_ name: String, _ client: CorePreviewClient) throws -> [String: Any] {
        guard let operation = client.state.operationID, let turn = client.state.turnID,
              let generation = client.state.coreGeneration else {
            throw Failure("Missing authoritative operation, turn or generation")
        }
        try require(client.state.submissionCount == 1, "More than one explicit submission")
        return ["scenario": name, "operation": operation, "turn_id": turn,
                "core_generation": generation, "submission_count": client.state.submissionCount,
                "submitted_text": client.state.submittedText,
                "response": client.state.committedText as Any? ?? NSNull(),
                "phase": client.state.phase.rawValue]
    }

    @MainActor
    static func run(normal: CorePreviewConfiguration, dropped: CorePreviewConfiguration) async throws -> [[String: Any]] {
        var results: [[String: Any]] = []

        let completion = try await connected(normal)
        defer { completion.retire() }
        try require(completion.send(text: "ios04 real Core network completion"), "Normal send was not accepted locally")
        try await wait("durable Core completion") { completion.state.phase == .completed }
        try require(completion.state.committedText == "mock reply", "Final response did not come from the Core adapter")
        results.append(try record("normal", completion))
        completion.retire()

        let cancellation = try await connected(normal)
        defer { cancellation.retire() }
        try require(cancellation.send(text: "hold"), "Hold submission failed")
        let cancelledOperation = cancellation.state.operationID
        try await wait("real transient prefix") { cancellation.state.phase == .streaming && cancellation.state.partialText == "mock" }
        cancellation.cancel()
        try await wait("Core cancellation settles") { cancellation.state.phase == .interrupted }
        try require(cancellation.state.operationID == cancelledOperation, "Cancellation changed the operation")
        try require(cancellation.state.cancellationAccepted == true, "Missing actual cancellation receipt")
        try require(cancellation.state.committedText == nil, "Cancelled reply was committed")
        results.append(try record("cancel", cancellation))
        cancellation.retire()

        let recovery = try await connected(normal)
        defer { recovery.retire() }
        try require(recovery.send(text: "hold"), "Recovery submission failed")
        try await wait("recovery prefix") { recovery.state.phase == .streaming }
        let recoveredOperation = recovery.state.operationID
        let recoveredTurn = recovery.state.turnID
        let initialLease = recovery.state.lastAppliedLease
        recovery.setActive(false)
        try require(!recovery.state.isActive, "Background did not suspend the client")
        recovery.setActive(true)
        try await wait("foreground original operation") {
            recovery.state.phase == .streaming && recovery.state.lastAppliedLease > initialLease
        }
        let foregroundLease = recovery.state.lastAppliedLease
        recovery.disconnect()
        try require(recovery.state.connection == .disconnected, "Explicit disconnect did not take effect")
        recovery.reconnect()
        try await wait("reconnected original operation") {
            recovery.state.connection == .online && recovery.state.phase == .streaming
                && recovery.state.lastAppliedLease > foregroundLease
        }
        try require(recovery.state.operationID == recoveredOperation && recovery.state.turnID == recoveredTurn,
                    "Recovery changed the operation or turn")
        recovery.cancel()
        try await wait("recovery cleanup cancellation") { recovery.state.phase == .interrupted }
        results.append(try record("recovery", recovery))
        recovery.retire()

        let lostReceipt = try await connected(dropped)
        defer { lostReceipt.retire() }
        try require(lostReceipt.send(text: "ios04 lost submit response"), "Dropped-response send failed locally")
        let uncertainOperation = lostReceipt.state.operationID
        try await wait("actual HTTP response loss") { lostReceipt.state.phase == .unknown && lostReceipt.state.error != nil }
        try require(lostReceipt.state.operationID == uncertainOperation, "Lost receipt discarded operation identity")
        lostReceipt.reconnect()
        try await wait("query durable operation after lost response") { lostReceipt.state.phase == .completed }
        try require(lostReceipt.state.operationID == uncertainOperation, "Recovery allocated a second operation")
        try require(lostReceipt.state.committedText == "mock reply", "Recovered result differs from Core")
        results.append(try record("lost-submit-response", lostReceipt))
        return results
    }

    @MainActor
    static func main() async {
        do {
            let environment = ProcessInfo.processInfo.environment
            guard let normal = environment["AETHERIA_CORE_CONFIG_BASE64"],
                  let dropped = environment["AETHERIA_CORE_DROP_CONFIG_BASE64"] else {
                throw Failure("Run this probe through clients/ios/scripts/core_network_checks.py")
            }
            let results = try await run(normal: CorePreviewConfiguration(base64Encoded: normal),
                                        dropped: CorePreviewConfiguration(base64Encoded: dropped))
            let data = try JSONSerialization.data(withJSONObject: ["status": "passed", "scenarios": results],
                                                  options: [.sortedKeys])
            print("IOS04_CORE_PROBE_RESULT " + String(decoding: data, as: UTF8.self))
        } catch {
            // No configuration, bearer token or raw HTTP body is printed.
            let message = (error as? Failure)?.description ?? "Core network probe failed"
            fputs(message + "\n", stderr)
            exit(1)
        }
    }
}
