import Foundation

public struct CoreConversationsSession: Equatable, Sendable {
    public internal(set) var scope: CorePreviewScope?
    public internal(set) var page: CoreConversationsPage?
    public internal(set) var isActive = false
    public internal(set) var isOnline = false
    public internal(set) var isLoading = false
    public internal(set) var requiresReload = false
    public internal(set) var error: String?
    public internal(set) var lastAppliedLease: UInt64 = 0
    public internal(set) var requestCount = 0
    public init() {}
    public var canLoadFirst: Bool { isActive && isOnline && scope != nil && !isLoading }
    public var canLoadNext: Bool { canLoadFirst && !requiresReload && page?.nextCursor != nil }
}

/// Exactly one page and one request. It cannot send or stop an operation and
/// never issues reads merely because the app reconnects or becomes foreground.
@MainActor
public final class CoreConversationsClient {
    public private(set) var state = CoreConversationsSession()
    private let configuration: CorePreviewConfiguration
    private let transport: any CoreConversationsTransporting
    private let onChange: (CoreConversationsSession) -> Void
    private var work: Task<Void, Never>?
    private var lease: UInt64 = 0

    public convenience init(configuration: CorePreviewConfiguration,
                            onChange: @escaping (CoreConversationsSession) -> Void = { _ in }) {
        self.init(configuration: configuration, transport: CoreConversationsTransport(configuration: configuration),
                  onChange: onChange)
    }

    public init(configuration: CorePreviewConfiguration, transport: any CoreConversationsTransporting,
                onChange: @escaping (CoreConversationsSession) -> Void = { _ in }) {
        self.configuration = configuration
        self.transport = transport
        self.onChange = onChange
    }

    deinit { work?.cancel() }

    public func bind(scope: CorePreviewScope?, active: Bool, online: Bool) {
        let validScope = scope.flatMap { $0.valid && $0.bridgeID == configuration.bridgeID ? $0 : nil }
        let changed = validScope != state.scope
        let available = online && validScope != nil
        guard changed || active != state.isActive || available != state.isOnline else { return }
        retireWork()
        let previouslyBound = state.scope != nil
        change {
            $0.scope = validScope
            $0.isActive = active
            $0.isOnline = available
            $0.isLoading = false
            if changed {
                $0.page = nil
                $0.requiresReload = previouslyBound
                $0.error = previouslyBound ? "conversations_scope_changed" : nil
            }
            if scope != nil && validScope == nil { $0.error = "invalid_configuration" }
        }
    }

    @discardableResult public func loadFirst() -> Bool {
        guard state.canLoadFirst else { return false }
        return load(cursor: nil)
    }

    @discardableResult public func loadNext() -> Bool {
        guard state.canLoadNext, let cursor = state.page?.nextCursor else { return false }
        return load(cursor: cursor)
    }

    public func retire() {
        retireWork()
        change { $0 = CoreConversationsSession() }
    }

    private func load(cursor: CoreConversationsCursor?) -> Bool {
        guard let scope = state.scope, state.requestCount < Int.max, let token = nextLease() else { return false }
        change { $0.isLoading = true; $0.error = nil; $0.requestCount += 1 }
        work = Task { [weak self] in
            guard let self, self.current(token, scope: scope) else { return }
            do {
                let reply = try await self.transport.page(scope: scope, cursor: cursor)
                guard self.current(token, scope: scope) else { return }
                guard reply.scope == scope, reply.page.validates(scope: scope, cursor: cursor)
                else { throw CorePreviewError.invalidResponse }
                self.change {
                    $0.page = reply.page
                    $0.requiresReload = false
                    $0.lastAppliedLease = token
                }
                self.finish(token, scope: scope)
            } catch { self.failed(error, token: token, scope: scope) }
        }
        return true
    }

    private func failed(_ error: Error, token: UInt64, scope: CorePreviewScope) {
        guard current(token, scope: scope) else { return }
        let code = (error as? CorePreviewError)?.code ?? "transport"
        change {
            $0.error = code
            if ["invalid_cursor", "stale_core", "stale_owner", "scope_mismatch", "archived"].contains(code) {
                $0.requiresReload = true
            }
            if ["stale_core", "stale_owner", "scope_mismatch", "archived"].contains(code) { $0.page = nil }
        }
        finish(token, scope: scope)
    }

    private func finish(_ token: UInt64, scope: CorePreviewScope) {
        guard current(token, scope: scope) else { return }
        work = nil
        change { $0.isLoading = false }
    }

    private func current(_ token: UInt64, scope: CorePreviewScope) -> Bool {
        lease == token && state.scope == scope && state.isActive && state.isOnline && !Task.isCancelled
    }

    private func nextLease() -> UInt64? {
        guard lease < UInt64.max else { return nil }
        lease += 1
        return lease
    }

    private func retireWork() {
        _ = nextLease()
        work?.cancel()
        work = nil
    }

    private func change(_ update: (inout CoreConversationsSession) -> Void) {
        let previous = state
        update(&state)
        if previous != state { onChange(state) }
    }
}
