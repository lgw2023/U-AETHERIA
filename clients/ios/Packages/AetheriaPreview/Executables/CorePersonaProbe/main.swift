import AetheriaPreview
import Foundation

private struct Failure: Error { let step: String }
private struct Fixture: Decodable { let reject, suggestion, secondary, peer, other: String }

@main @MainActor
struct CorePersonaProbe {
    static func main() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let encoded = env["AETHERIA_CORE_PERSONA_CONFIG_BASE64"],
            let json = env["AETHERIA_CORE_PERSONA_FIXTURE"]
        else { throw Failure(step: "configuration") }
        let fixture = try JSONDecoder().decode(Fixture.self, from: Data(json.utf8))
        let config = try CorePreviewConfiguration(base64Encoded: encoded)
        let session = CorePreviewTransport(configuration: config)
        var anchor = try await session.session().scope
        let trace = CoreRoleTrace()
        let client = CorePersonaClient(
            transport: CorePersonaTransport(configuration: config, observe: { trace.append($0) }))
        client.bind(anchor)
        func check(_ condition: Bool, _ step: String) throws {
            if !condition { throw Failure(step: step + " " + client.message) }
        }
        func control(_ change: PersonaChange, pending: Bool = false) async throws {
            guard let cmd = client.prepare(change) else {
                throw Failure(step: "prepare " + change.action)
            }
            await client.confirm(cmd)
            try check(
                pending ? client.pending == cmd : client.pending == nil && client.message == "Core 已确认提交。",
                change.action)
        }
        func suggestions() async throws {
            await client.listCandidates()
            try check(client.candidates.isEmpty && client.nextCandidates != nil, "filtered first page")
            await client.listCandidates(more: true)
        }
        await client.refresh()
        try check(client.current?.fields.isEmpty == true && client.current?.version == 1, "initial")
        try await suggestions()
        await client.inspect(fixture.reject)
        try await control(.reject(fixture.reject, 1))
        try await suggestions()
        await client.inspect(fixture.suggestion)
        let refs = client.candidate?.evidenceRefs ?? []
        try check(
            refs.count == 4 && refs.filter { $0.modelCited == true }.count == 2, "reviewed sources")
        try await control(
            .editCandidate(fixture.suggestion, 1, PersonaValue(value: "简明", scene: "说明时")))
        await client.inspect(fixture.suggestion)
        try await control(.accept(fixture.suggestion, 2))
        try check(client.current?.fields["expression_style"]?.value == "简明", "accept")
        try await control(.lock("interest", true))
        try await control(.edit("interest", PersonaValue(value: "园艺", scene: "户外")))
        try await control(.lock("interest", false))
        let roles = CoreRolesTransport(configuration: config)
        let directory = try await roles.roles(source: anchor, cursor: nil)
        for (char, chat) in [(anchor.characterID, fixture.secondary), (fixture.peer, fixture.other)] {
            guard let role = directory.items.first(where: { $0.id == char }),
                let item = try await roles.conversations(source: anchor, role: role, cursor: nil).items
                    .first(where: { $0.id == chat })
            else { throw Failure(step: "workspace directory") }
            client.bind(try await roles.select(source: anchor, role: role, item: item).scope)
            await client.refresh()
            try check(client.current?.version == (char == fixture.peer ? 1 : 3), "workspace authority")
        }
        client.bind(anchor)
        await client.refresh()
        try await control(.edit("interest", nil))
        try check(client.current?.fields.isEmpty == true, "forgotten uncited source")
        await client.listVersions()
        await client.preview(2)
        try check(client.history?.fields.isEmpty == true, "historical redaction")
        try await control(.rollback(2))
        try check(client.current?.version == 5 && client.current?.fields.isEmpty == true, "rollback")
        try await control(.pause(true), pending: true)
        let old = anchor
        anchor = try await session.session().scope
        try check(old.coreGeneration != anchor.coreGeneration, "Core restart")
        client.bind(anchor)
        await client.recover()
        try check(client.pending == nil && client.current?.paused == true, "original receipt")
        try await control(.pause(false))
        try await control(.lock("interest", true), pending: true)
        try check(client.message.contains("仍未知") && client.prepare(.pause(true)) == nil, "unknown")
        await client.recover()
        try check(client.pending == nil && client.message.contains("未提交"), "fenced")
        print(
            "IOS12_PERSONA_PROBE_RESULT " + "{\"bridge_id\":\"" + anchor.bridgeID + "\",\"observations\":"
                + (try trace.json()) + "}")
    }
}
