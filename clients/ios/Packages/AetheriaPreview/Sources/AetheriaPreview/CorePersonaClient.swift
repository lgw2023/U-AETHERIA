import Combine
import Foundation

@MainActor
public final class CorePersonaClient: ObservableObject {
    @Published public private(set) var scope: CorePreviewScope?
    @Published public private(set) var stamp: PersonaStamp?
    @Published public private(set) var current: PersonaDocument?
    @Published public private(set) var history: PersonaDocument?
    @Published public private(set) var candidate: PersonaCandidate?
    @Published public private(set) var versions: [PersonaVersion] = []
    @Published public private(set) var candidates: [PersonaCandidate] = []
    @Published public private(set) var nextVersions: PersonaCursor?
    @Published public private(set) var nextCandidates: PersonaCursor?
    @Published public private(set) var pending: PersonaCommand?
    @Published public private(set) var writing = false
    @Published public private(set) var reading = false
    @Published public private(set) var message = ""
    @Published public var draftValue = ""
    @Published public var draftScene = ""
    @Published public private(set) var draftTarget: String?
    private let transport: any CorePersonaTransporting
    private let onPending: (Bool) -> Void
    private var prepared: PersonaCommand?
    private var draftStamp: PersonaStamp?
    private var draftOrigin: Int?
    private var expiry: Task<Void, Never>?
    private var readLease = UUID()
    private var writeLease = UUID()

    public convenience init(
        transport: CorePersonaTransport, onPending: @escaping (Bool) -> Void = { _ in }
    ) {
        self.init(service: transport, onPending: onPending)
    }

    init(
        service transport: any CorePersonaTransporting, onPending: @escaping (Bool) -> Void = { _ in }
    ) {
        self.transport = transport
        self.onPending = onPending
    }

    public func bind(_ newScope: CorePreviewScope?) {
        guard scope != newScope else { return }
        retire()
        if let newScope, let pending, !pending.scope.sameAuthority(as: newScope) {
            scope = nil
            return
        }
        scope = newScope
    }

    public func invalidate(permission: Int?, active: Bool) {
        if !active || (permission != nil && permission != stamp?.permissionVersion) { retire() }
    }

    private func clearDraft() {
        draftValue = ""
        draftScene = ""
        draftTarget = nil
        draftStamp = nil
        draftOrigin = nil
    }

    private func clearViews() {
        expiry?.cancel()
        expiry = nil
        prepared = nil
        stamp = nil
        current = nil
        history = nil
        candidate = nil
        versions = []
        candidates = []
        nextVersions = nil
        nextCandidates = nil
    }

    public func retire() {
        writeLease = UUID()
        writing = false
        readLease = UUID()
        reading = false
        clearViews()
        clearDraft()
        message = ""
    }

    private func read(_ work: (CorePreviewScope, UUID) async throws -> Void) async {
        guard let scope, !writing, pending == nil else { return }
        readLease = UUID()
        let lease = readLease
        reading = true
        prepared = nil
        defer { if lease == readLease { reading = false } }
        do { try await work(scope, lease) } catch {
            guard lease == readLease else { return }
            clearViews()
            if case CorePreviewError.server(409, "version_conflict") = error {
                message = "人格或依据版本已变化，请刷新后核对草稿。"
            } else {
                clearDraft()
                message = "暂时无法读取人格，请重新核对连接与权限。"
            }
        }
    }

    public func refresh() async {
        let previous = draftStamp ?? stamp
        clearViews()
        await read { scope, lease in
            let latest = try await transport.status(scope)
            guard lease == readLease else { return }
            if let previous,
                previous.permissionVersion != latest.permissionVersion
                    || previous.anchorVersion != latest.anchorVersion
            {
                clearDraft()
            }
            let doc = try await transport.document(scope, latest, version: nil)
            guard lease == readLease else { return }
            stamp = latest
            applyCurrent(doc)
            scheduleRevalidation(scope, latest)
            message = ""
        }
    }

    // A source conversation can retire without changing the persona or memory revision.
    // Renew visible projections without dismissing an editor or replacing the owner's draft.
    private func scheduleRevalidation(_ scope: CorePreviewScope, _ expected: PersonaStamp) {
        expiry?.cancel()
        expiry = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 60_000_000_000)
            guard !Task.isCancelled else { return }
            await self?.revalidate(scope, expected)
        }
    }

    private func revalidate(_ scope: CorePreviewScope, _ expected: PersonaStamp) async {
        guard self.scope == scope, stamp == expected, pending == nil else { return }
        let lease = readLease
        let selectedVersion = history?.version
        let selectedCandidate = candidate?.id
        defer {
            if self.scope == scope, stamp == expected, pending == nil {
                scheduleRevalidation(scope, expected)
            }
        }
        do {
            let next = try await transport.status(scope)
            guard lease == readLease, self.scope == scope, stamp == expected else { return }
            if next != expected {
                await refresh()
                return
            }
            let doc = try await transport.document(scope, next, version: nil)
            var preview: PersonaDocument?
            var detail: PersonaCandidate?
            if let selectedVersion { preview = try await transport.document(scope, next, version: selectedVersion) }
            if let selectedCandidate { detail = try await transport.inspect(scope, next, id: selectedCandidate) }
            guard lease == readLease, self.scope == scope, stamp == expected else { return }
            applyCurrent(doc)
            history = preview
            candidate = detail
            if detail?.evidenceState == "invalid" {
                clearDraft()
                prepared = nil
            }
        } catch {
            guard lease == readLease, self.scope == scope, stamp == expected else { return }
            retire()
            message = "暂时无法核对来源，请刷新人格。"
        }
    }

    public func listVersions(more: Bool = false) async {
        guard let stamp, !more || nextVersions != nil else { return }
        let after = more ? nextVersions : nil
        await read { scope, lease in
            let page = try await transport.versions(scope, stamp, after: after)
            guard lease == readLease else { return }
            versions = (more ? versions : []) + page.items
            nextVersions = page.next
        }
    }

    public func listCandidates(more: Bool = false) async {
        guard let stamp, !more || nextCandidates != nil else { return }
        let after = more ? nextCandidates : nil
        candidate = nil
        await read { scope, lease in
            let page = try await transport.candidates(scope, stamp, after: after)
            guard lease == readLease else { return }
            candidates = (more ? candidates : []) + page.items
            nextCandidates = page.next
        }
    }

    public func preview(_ version: Int) async {
        guard let stamp else { return }
        history = nil
        await read { scope, lease in
            let doc = try await transport.document(scope, stamp, version: version)
            if lease == readLease { history = doc }
        }
    }

    public func inspect(_ id: String) async {
        guard let stamp else { return }
        candidate = nil
        await read { scope, lease in
            let row = try await transport.inspect(scope, stamp, id: id)
            guard lease == readLease else { return }
            candidate = row
            if row.after == nil {
                clearDraft()
            } else {
                beginDraft(target: "candidate." + row.id, value: row.after)
            }
        }
    }

    private func applyCurrent(_ doc: PersonaDocument) {
        current = doc
        if let id = draftTarget, draftOrigin != nil, doc.fields[id] == nil {
            // The editor may contain a value copied from a projection that Core has now withdrawn.
            clearDraft()
            prepared = nil
        }
    }

    public func beginDraft(target: String, value: PersonaValue?) {
        guard draftTarget != target else { return }
        draftTarget = target
        draftStamp = stamp
        draftOrigin = current?.fieldOrigins[target]
        draftValue = value?.value ?? ""
        draftScene = value?.scene ?? ""
        prepared = nil
    }

    private func allows(_ change: PersonaChange) -> Bool {
        guard let current, let stamp, current.version == stamp.personaVersion else { return false }
        switch change {
        case .edit(let id, let value):
            return current.fieldSchema.contains { $0.id == id && $0.editable } && (value?.valid ?? true)
        case .lock(let id, let locked):
            return current.fieldSchema.contains { $0.id == id && $0.editable && $0.locked != locked }
        case .pause(let paused): return paused != current.paused
        case .rollback(let target): return history?.version == target && target < current.version
        case .accept(let id, let v), .reject(let id, let v), .editCandidate(let id, let v, _):
            guard let candidate, candidate.id == id, candidate.version == v,
                candidate.status == "pending",
                candidate.evidenceState == "valid"
            else { return false }
            if case .editCandidate(_, _, let value) = change { return value.valid }
            return true
        }
    }

    public func prepare(_ change: PersonaChange) -> PersonaCommand? {
        guard let scope, let stamp, !reading, !writing, pending == nil, allows(change) else {
            return nil
        }
        let cmd = PersonaCommand(
            scope: scope, key: "ios12-" + UUID().uuidString.lowercased(), stamp: stamp, change: change)
        prepared = cmd
        return cmd
    }

    public func confirm(_ command: PersonaCommand) async {
        guard prepared == command, scope == command.scope, stamp == command.stamp, !reading, !writing,
            pending == nil, allows(command.change)
        else { return }
        pending = command
        onPending(true)
        readLease = UUID()
        clearViews()
        await resolve(command, scope: command.scope, historical: false)
    }

    public func recover() async {
        guard let scope, let command = pending, command.scope.sameAuthority(as: scope), !writing else {
            return
        }
        await resolve(command, scope: scope, historical: true)
    }

    private func resolve(_ cmd: PersonaCommand, scope: CorePreviewScope, historical: Bool) async {
        writeLease = UUID()
        let lease = writeLease
        writing = true
        do {
            let outcome = try await transport.reconcile(scope, cmd, historical: historical)
            guard lease == writeLease, pending == cmd else { return }
            writing = false
            guard outcome != .unknown else {
                message = "结果仍未知，已保留原请求。"
                return
            }
            clearDraft()
            pending = nil
            onPending(false)
            await refresh()
            guard lease == writeLease else { return }
            message = outcome == .committed ? "Core 已确认提交。" : "原请求未提交，请重新核对后确认。"
        } catch {
            guard lease == writeLease, pending == cmd else { return }
            writing = false
            if !historical, case CorePreviewError.server(409, let code) = error,
                [
                    "version_conflict", "persona_permission_changed", "evidence_unavailable", "review_closed",
                    "field_locked", "field_read_only",
                ].contains(code)
            {
                pending = nil
                onPending(false)
                if code != "version_conflict" { clearDraft() }
                await refresh()
                guard lease == writeLease else { return }
                if stamp?.permissionVersion != cmd.stamp.permissionVersion
                    || stamp?.anchorVersion != cmd.stamp.anchorVersion
                {
                    clearDraft()
                }
                if let latest = stamp {
                    message =
                        "请对照当前值与草稿重新确认。人格版本 \(cmd.stamp.personaVersion) → \(latest.personaVersion)，字段控制修订 \(cmd.stamp.controlRevision) → \(latest.controlRevision)，记忆修订 \(cmd.stamp.memoryRevision) → \(latest.memoryRevision)。"
                } else {
                    message = "版本或权限已变化，请重新读取人格。"
                }
            } else if !historical {
                await recover()
            } else {
                message = "历史结局待核对，已保留原请求。"
            }
        }
    }
}
