import Combine
import Foundation

/// A pending command survives loss of view, connection and Core generation.
@MainActor
public final class CoreMemoryClient: ObservableObject {
    @Published public private(set) var scope: CorePreviewScope?
    @Published public private(set) var permission: Int?
    @Published public private(set) var rows: [CoreMemoryRow] = []
    @Published public private(set) var selected: CoreMemoryRow?
    @Published public private(set) var sources: [CoreMemorySource] = []
    @Published public private(set) var next: CoreMemoryCursor?
    @Published public private(set) var nextSource: CoreMemoryCursor?
    @Published public private(set) var pending: CoreMemoryCommand?
    @Published public private(set) var reading = false
    @Published public private(set) var writing = false
    @Published public private(set) var message = ""
    @Published public var draft = ""

    private let transport: any CoreMemoryTransporting
    private let onPending: (Bool) -> Void
    private var readLease = UUID()
    private var writeLease = UUID()
    private var candidateList = true
    private var filter = CoreMemoryQuery()
    private var prepared: CoreMemoryCommand?
    private var draftTarget: String?

    public convenience init(transport: CoreMemoryTransport, onPending: @escaping (Bool) -> Void = { _ in }) {
        self.init(service: transport, onPending: onPending)
    }

    init(service: any CoreMemoryTransporting, onPending: @escaping (Bool) -> Void = { _ in }) {
        self.transport = service
        self.onPending = onPending
    }

    private func clearRead() {
        prepared = nil
        readLease = UUID()
        reading = false
        rows = []
        selected = nil
        sources = []
        next = nil
        nextSource = nil
        permission = nil
    }

    public func retire() {
        clearRead()
        writeLease = UUID()
        writing = false
        draftTarget = nil
        draft = ""
        message = pending == nil ? "" : "审核结果待核对。请核对原请求。"
    }

    public func bind(_ newScope: CorePreviewScope?) {
        guard scope != newScope else { return }
        retire()
        scope = newScope
    }

    public func invalidate(permission observed: Int?, active: Bool) {
        if !active || observed != nil && (permission != observed && (reading || permission != nil)) { retire() }
    }

    private func startRead() -> UUID {
        prepared = nil
        readLease = UUID()
        reading = true
        message = ""
        return readLease
    }

    private func failRead(_ error: Error, _ lease: UUID) {
        guard lease == readLease else { return }
        retire()
        let code = (error as? CorePreviewError)?.code
        switch code {
        case "evidence_unavailable": message = "Core 未批准该版本的来源访问。"
        case "unsupported_memory_center": message = "当前 Core 未提供记忆审核能力。"
        case "archived", "memory_permission_changed": message = "角色、会话或权限已变化。请重新核对当前角色。"
        default: message = "当前内容无法核对，请重新读取。"
        }
    }

    public func list(candidates: Bool, query: CoreMemoryQuery = .init(), more: Bool = false) async {
        guard let scope, pending == nil, !writing else { return }
        let cursor = more ? next : nil
        guard !more || cursor != nil && candidates == candidateList && query == filter else { return }
        let previous = permission
        clearRead()
        filter = query
        candidateList = candidates
        let lease = startRead()
        do {
            let version = try await transport.status(scope)
            guard lease == readLease else { return }
            if previous != nil && previous != version {
                draft = ""
                draftTarget = nil
            }
            let page =
                try await candidates
                ? transport.candidates(scope, version, after: cursor)
                : transport.search(scope, version, query: query, after: cursor)
            guard lease == readLease else { return }
            permission = version
            rows = page.items
            next = page.next
            reading = false
        } catch { failRead(error, lease) }
    }

    public func select(_ row: CoreMemoryRow) async {
        guard let scope, let permission, rows.contains(row), pending == nil, !reading else { return }
        sources = []
        nextSource = nil
        selected = nil
        let lease = startRead()
        do {
            let detail: CoreMemoryRow
            if row.candidate {
                detail = try await transport.inspect(scope, permission, id: row.id)
            } else {
                var cursor: CoreMemoryCursor?
                var current: CoreMemoryRow?
                repeat {
                    let page = try await transport.search(scope, permission, query: filter, after: cursor)
                    guard lease == readLease else { return }
                    current = page.items.first { $0.id == row.id }
                    cursor = page.next
                } while current == nil && cursor != nil
                guard let current else { throw CorePreviewError.invalidResponse }
                detail = current
            }
            guard lease == readLease else { return }
            if let index = rows.firstIndex(where: { $0.id == detail.id }) { rows[index] = detail }
            selected = detail
            if detail.content == nil {
                draft = ""
                draftTarget = nil
            } else if draftTarget != detail.id {
                draft = detail.content ?? ""
                draftTarget = detail.id
            }
            reading = false
        } catch { failRead(error, lease) }
    }

    public func evidence(more: Bool = false) async {
        guard let scope, let permission, let selected, selected.content != nil, pending == nil, !reading else {
            return
        }
        let cursor = more ? nextSource : nil
        guard !more || cursor != nil else { return }
        sources = []
        nextSource = nil
        let lease = startRead()
        do {
            let page = try await transport.evidence(scope, permission, target: selected, after: cursor)
            guard lease == readLease else { return }
            sources = page.items
            nextSource = page.next
            reading = false
            if sources.isEmpty { message = "当前版本没有获准展示的来源。" }
        } catch { failRead(error, lease) }
    }

    public func canPrepare(_ action: CoreMemoryAction) -> Bool {
        guard let scope, let permission, let selected, !reading, !writing, pending == nil else { return false }
        return CoreMemoryCommand.allows(scope, permission, selected, action, action.editsText ? draft : nil)
    }

    public func prepare(_ action: CoreMemoryAction) throws -> CoreMemoryCommand {
        guard let scope, let permission, let selected, !reading, !writing, pending == nil else {
            throw CorePreviewError.invalidResponse
        }
        let cmd = try CoreMemoryCommand(
            scope: scope, permission: permission, row: selected, action: action,
            content: action.editsText ? draft : nil)
        prepared = cmd
        return cmd
    }

    public func confirm(_ cmd: CoreMemoryCommand) async {
        guard prepared == cmd, scope == cmd.scope, permission == cmd.permission, selected?.id == cmd.target,
            selected?.version == cmd.version, !reading, !writing, pending == nil,
            !cmd.action.editsText || cmd.content == draft
        else { return }
        pending = cmd
        onPending(true)
        clearRead()
        writing = true
        writeLease = UUID()
        let lease = writeLease
        do {
            try await transport.review(cmd.scope, cmd)
            guard lease == writeLease else { return }
            finish(.committed, action: cmd.action)
        } catch {
            guard lease == writeLease else { return }
            writing = false
            if case .server(let status, let code) = error as? CorePreviewError,
                (status == 400 && code == "invalid_request")
                    || (status == 409
                        && [
                            "version_conflict", "memory_conflict", "review_closed", "proposal_unverified",
                            "subject_unresolved", "sensitive", "evidence_unavailable",
                        ].contains(code))
            {
                pending = nil
                onPending(false)
                await list(candidates: candidateList, query: filter)
                guard lease == writeLease else { return }
                if let current = rows.first(where: { $0.id == cmd.target }) { await select(current) }
                guard lease == writeLease else { return }
                message = "目标或审核条件已变化。请核对当前版本与编辑文字，再次确认。"
            } else {
                draft = ""
                draftTarget = nil
                message = "审核结果待核对。请核对原请求。"
            }
        }
    }

    public func recover() async {
        guard let scope, let cmd = pending, scope.sameAuthority(as: cmd.scope), !writing else { return }
        writeLease = UUID()
        let lease = writeLease
        writing = true
        do {
            let outcome = try await transport.outcome(scope, cmd)
            guard lease == writeLease else { return }
            finish(outcome, action: cmd.action)
        } catch {
            guard lease == writeLease else { return }
            writing = false
            message = "尚未取得历史结局。原命令仍待核对。"
        }
    }

    private func finish(_ outcome: CoreMemoryOutcome, action: CoreMemoryAction) {
        writing = false
        if outcome == .unknown {
            message = "结果仍未知，保留原请求。"
            return
        }
        pending = nil
        onPending(false)
        draft = ""
        draftTarget = nil
        if outcome == .notCommitted {
            message = "原请求未提交。请重新读取目标后确认。"
        } else if action == .forget {
            message = "Core 已确认停止在本机使用（suppressed_local）。"
        } else {
            message = "Core 已确认提交。可重新读取当前版本。"
        }
    }
}
