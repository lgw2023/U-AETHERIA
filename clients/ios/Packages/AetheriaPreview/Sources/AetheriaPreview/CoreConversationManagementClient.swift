import Foundation

public struct CoreManagementSession: Equatable, Sendable {
    public internal(set) var scope: CorePreviewScope?
    public internal(set) var isActive = false
    public internal(set) var isOnline = false
    public internal(set) var isBusy = false
    public internal(set) var filterState = "active"
    public internal(set) var page: CoreConversationsPage?
    public internal(set) var target: CoreManagementTarget?
    public internal(set) var pending: CoreManagementCommand?
    public internal(set) var result: CoreManagementResult?
    public internal(set) var error: String?
    public internal(set) var lastAppliedLease: UInt64 = 0
    public init() {}

    public var canRead: Bool { isActive && isOnline && scope != nil && !isBusy && pending == nil }
    public var canReconcile: Bool {
        guard isActive, isOnline, !isBusy, let scope, let pending else { return false }
        return pending.canReplay(in: scope)
    }
}

/// Independent, one-page reader and single immutable pending write. The Store
/// must additionally gate submit against the current chat operation/selection
/// and prevent send/switch while a management write is pending.
@MainActor
public final class CoreConversationManagementClient {
    public private(set) var state = CoreManagementSession()
    private let configuration: CorePreviewConfiguration
    private let transport: any CoreConversationManagementTransporting
    private let onChange: (CoreManagementSession) -> Void
    private var task: Task<Void, Never>?
    private var lease: UInt64 = 0

    public convenience init(configuration: CorePreviewConfiguration,
                            onChange: @escaping (CoreManagementSession) -> Void = { _ in }) {
        self.init(configuration: configuration, transport: CoreConversationManagementTransport(configuration: configuration),
                  onChange: onChange)
    }

    public init(configuration: CorePreviewConfiguration, transport: any CoreConversationManagementTransporting,
                onChange: @escaping (CoreManagementSession) -> Void = { _ in }) {
        self.configuration = configuration
        self.transport = transport
        self.onChange = onChange
    }

    deinit { task?.cancel() }

    public func bind(scope: CorePreviewScope?, active: Bool, online: Bool) {
        let valid = scope.flatMap { $0.valid && $0.bridgeID == configuration.bridgeID ? $0 : nil }
        let available = online && valid != nil
        guard valid != state.scope || active != state.isActive || available != state.isOnline else { return }
        retire()
        change {
            $0.scope = valid
            $0.isActive = active
            $0.isOnline = available
            $0.page = nil
            $0.target = nil
            $0.result = nil
            $0.error = $0.pending == nil ? nil : "management_unknown"
        }
    }

    @discardableResult public func loadFirst(filterState: String) -> Bool {
        guard ["active", "archived"].contains(filterState), state.canRead else { return false }
        change { $0.filterState = filterState; $0.page = nil; $0.target = nil }
        return load(cursor: nil)
    }

    @discardableResult public func loadNext() -> Bool {
        guard state.canRead, let cursor = state.page?.nextCursor else { return false }
        return load(cursor: cursor)
    }

    @discardableResult public func preview(id: String) -> Bool {
        guard state.canRead, let scope = state.scope, CoreManagementCommand.identifier(id),
              let token = start() else { return false }
        change { $0.target = nil }
        task = Task { [weak self] in
            guard let self, self.current(token, scope: scope) else { return }
            do {
                let target = try await self.transport.target(scope: scope, id: id)
                guard self.current(token, scope: scope) else { return }
                guard target.item.conversationID == id, target.permissionVersion > 0
                else { throw CorePreviewError.invalidResponse }
                self.change { $0.target = target; $0.lastAppliedLease = token }
                self.finish(token, scope: scope)
            } catch { self.fail(error, token: token, scope: scope, writing: false) }
        }
        return true
    }

    public func dismissPreview() {
        guard state.pending == nil else { return }
        retire()
        change { $0.target = nil; $0.error = nil }
    }

    @discardableResult public func submit(_ command: CoreManagementCommand) -> Bool {
        guard state.canRead, let scope = state.scope, command.scope == scope else { return false }
        // The user must confirm the fresh target projection, not stale list data.
        if command.action != .create {
            guard let target = state.target, command.targetID == target.item.conversationID,
                  command.expectedPermissionVersion == target.permissionVersion,
                  command.expectedRevision == (command.action == .rename ? target.item.metadataRevision : target.item.version)
            else { return false }
        } else {
            guard let page = state.page, command.expectedPermissionVersion == page.parent.permissionVersion
            else { return false }
        }
        change { $0.pending = command; $0.result = nil; $0.target = nil; $0.page = nil }
        return execute(command, scope: scope)
    }

    @discardableResult public func reconcile() -> Bool {
        guard state.canReconcile, let scope = state.scope, let command = state.pending else { return false }
        return execute(command, scope: scope)
    }

    private func load(cursor: CoreConversationsCursor?) -> Bool {
        guard let scope = state.scope, let token = start() else { return false }
        let filter = state.filterState
        task = Task { [weak self] in
            guard let self, self.current(token, scope: scope) else { return }
            do {
                let reply = try await self.transport.page(scope: scope, filterState: filter, cursor: cursor)
                guard self.current(token, scope: scope) else { return }
                guard reply.scope == scope, reply.page.parent.state == "active",
                      reply.page.items.allSatisfy({ $0.state == filter }),
                      reply.page.nextCursor.map({ $0.filterState == filter }) ?? true,
                      reply.page.validates(scope: scope, cursor: cursor) else { throw CorePreviewError.invalidResponse }
                self.change { $0.page = reply.page; $0.target = nil; $0.lastAppliedLease = token }
                self.finish(token, scope: scope)
            } catch { self.fail(error, token: token, scope: scope, writing: false) }
        }
        return true
    }

    private func execute(_ command: CoreManagementCommand, scope: CorePreviewScope) -> Bool {
        guard let token = start() else { return false }
        task = Task { [weak self] in
            guard let self, self.current(token, scope: scope) else { return }
            do {
                let result = try await self.transport.execute(scope: scope, command: command)
                guard self.current(token, scope: scope), self.state.pending == command else { return }
                guard result.requestKey == command.requestKey, result.action == command.action,
                      command.targetID.map({ $0 == result.conversationID }) ?? true,
                      result.current.conversationID == result.conversationID else { throw CorePreviewError.invalidResponse }
                self.change {
                    $0.result = result; $0.pending = nil; $0.page = nil
                    $0.target = nil; $0.lastAppliedLease = token
                }
                self.finish(token, scope: scope)
            } catch { self.fail(error, token: token, scope: scope, writing: true) }
        }
        return true
    }

    private func fail(_ error: Error, token: UInt64, scope: CorePreviewScope, writing: Bool) {
        guard current(token, scope: scope) else { return }
        let code = (error as? CorePreviewError)?.code ?? "transport"
        change {
            $0.error = code
            $0.page = nil
            $0.target = nil
            // These Core rejections happen after the immutable receipt lookup.
            // All other failures leave the original key/payload available for
            // explicit reconciliation, including lost response and stale Core.
            if writing, let typed = error as? CorePreviewError, case .server(409, let reason) = typed,
               ["version_conflict", "id_conflict"].contains(reason) { $0.pending = nil }
        }
        finish(token, scope: scope)
    }

    private func start() -> UInt64? {
        guard !state.isBusy, lease < UInt64.max else { return nil }
        lease += 1
        change { $0.isBusy = true; $0.error = nil }
        return lease
    }

    private func finish(_ token: UInt64, scope: CorePreviewScope) {
        guard current(token, scope: scope) else { return }
        task = nil
        change { $0.isBusy = false }
    }

    private func retire() {
        if lease < UInt64.max { lease += 1 }
        task?.cancel()
        task = nil
        change { $0.isBusy = false }
    }

    private func current(_ token: UInt64, scope: CorePreviewScope) -> Bool {
        lease == token && state.scope == scope && state.isActive && state.isOnline && !Task.isCancelled
    }

    private func change(_ update: (inout CoreManagementSession) -> Void) {
        let previous = state
        update(&state)
        if previous != state { onChange(state) }
    }
}
