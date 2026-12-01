import Foundation
import AetheriaPreview

private enum ProbeFailure: Error { case missingConfiguration, invariant }
private func require(_ ok: Bool) throws { if !ok { throw ProbeFailure.invariant } }

@main
struct CoreManagementProbe {
    static func main() async throws {
        guard let encoded = ProcessInfo.processInfo.environment["AETHERIA_CORE_MANAGEMENT_CONFIG_BASE64"]
        else { throw ProbeFailure.missingConfiguration }
        let configuration = try CorePreviewConfiguration(base64Encoded: encoded)
        let scope = try await CorePreviewTransport(configuration: configuration).session().scope
        let transport = CoreConversationManagementTransport(configuration: configuration)
        let first = try await transport.page(scope: scope, filterState: "active", cursor: nil)
        let create = try CoreManagementCommand(scope: scope, action: .create, permissionVersion: first.page.parent.permissionVersion)
        var dropped = false
        do { _ = try await transport.execute(scope: scope, command: create) }
        catch { dropped = true }
        try require(dropped)
        let made = try await transport.execute(scope: scope, command: create)
        try require(made.conversationID != scope.conversationID && made.current.title == nil && made.changed)
        let target = try await transport.target(scope: scope, id: made.conversationID)
        let rename = try CoreManagementCommand(scope: scope, action: .rename, target: target.item,
                                                permissionVersion: target.permissionVersion, title: "  合成 🌱  ")
        let renamed = try await transport.execute(scope: scope, command: rename)
        try require(renamed.current.title == "合成 🌱")
        let clear = try CoreManagementCommand(scope: scope, action: .rename, target: renamed.current,
                                               permissionVersion: target.permissionVersion, title: " \u{3000} ")
        let cleared = try await transport.execute(scope: scope, command: clear)
        let oldRename = try await transport.execute(scope: scope, command: rename)
        try require(oldRename.metadataRevision == renamed.metadataRevision && oldRename.current == cleared.current)
        let stale = try CoreManagementCommand(scope: scope, action: .rename, target: target.item,
                                               permissionVersion: target.permissionVersion, title: "stale")
        var conflict = false
        do { _ = try await transport.execute(scope: scope, command: stale) }
        catch let error as CorePreviewError { conflict = error == .server(status: 409, code: "version_conflict") }
        try require(conflict)
        let archive = try CoreManagementCommand(scope: scope, action: .archive, target: cleared.current,
                                                 permissionVersion: target.permissionVersion)
        let archived = try await transport.execute(scope: scope, command: archive)
        let activePage = try await transport.page(scope: scope, filterState: "active", cursor: nil)
        let archivedPage = try await transport.page(scope: scope, filterState: "archived", cursor: nil)
        try require(!activePage.page.items.contains { $0.conversationID == made.conversationID }
                    && archivedPage.page.items.contains { $0 == archived.current })
        let restore = try CoreManagementCommand(scope: scope, action: .restore, target: archived.current,
                                                 permissionVersion: target.permissionVersion)
        let restored = try await transport.execute(scope: scope, command: restore)
        let oldArchive = try await transport.execute(scope: scope, command: archive)
        try require(oldArchive.state == "archived" && oldArchive.current == restored.current)
        let records = try [made, renamed, cleared, oldRename, archived, restored, oldArchive].map { result -> [String: Any] in
            ["request_key": result.requestKey, "action": result.action.rawValue,
             "receipt": ["conversation_id": result.conversationID, "state": result.state,
                         "version": result.version, "metadata_revision": result.metadataRevision, "changed": result.changed],
             "current": try JSONSerialization.jsonObject(with: JSONEncoder().encode(result.current))]
        }
        let data = try JSONSerialization.data(withJSONObject: ["records": records, "dropped": dropped, "conflict": conflict],
                                               options: [.sortedKeys])
        guard let line = String(data: data, encoding: .utf8) else { throw ProbeFailure.invariant }
        print("IOS08_MANAGEMENT_PROBE_RESULT \(line)")
    }
}
