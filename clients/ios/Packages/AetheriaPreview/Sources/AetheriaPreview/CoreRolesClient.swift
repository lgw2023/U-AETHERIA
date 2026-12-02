import Foundation

public struct CoreRolesSession: Equatable, Sendable {
    public fileprivate(set) var source: CorePreviewScope?
    public fileprivate(set) var directory: CoreRolesPage?
    public fileprivate(set) var role: CoreRole?
    public fileprivate(set) var conversations: CoreConversationsPage?
    public fileprivate(set) var busy = false
    public fileprivate(set) var selecting = false
    public fileprivate(set) var error: String?
    public init() {}
}

@MainActor
public final class CoreRolesClient {
    public private(set) var state = CoreRolesSession()
    private let transport: any CoreRolesTransporting
    private let changed: (CoreRolesSession) -> Void
    private var task: Task<Void, Never>?
    private var lease = UUID()

    public convenience init(configuration: CorePreviewConfiguration, observe: (@Sendable (Data) -> Void)? = nil,
                changed: @escaping (CoreRolesSession) -> Void) {
        self.init(transport: CoreRolesTransport(configuration: configuration, observe: observe), changed: changed)
    }

    init(transport: any CoreRolesTransporting, changed: @escaping (CoreRolesSession) -> Void) {
        self.transport = transport
        self.changed = changed
    }

    deinit { task?.cancel() }

    public func bind(_ scope: CorePreviewScope?) {
        guard scope != state.source else { return }
        retire()
        state.source = scope
        changed(state)
    }

    public func retire() {
        lease = UUID()
        task?.cancel()
        task = nil
        state = .init()
        changed(state)
    }

    public func roles(next: Bool = false) {
        guard let source = state.source, !state.busy else { return }
        let cursor = next ? state.directory?.next : nil
        guard !next || cursor != nil else { return }
        state.directory = nil
        state.role = nil
        state.conversations = nil
        run { [transport] in
            let page = try await transport.roles(source: source, cursor: cursor)
            return { self.state.directory = page }
        }
    }

    public func browse(_ role: CoreRole, next: Bool = false) {
        guard let source = state.source, !state.busy, state.directory?.items.contains(role) == true else { return }
        let cursor = next ? state.conversations?.nextCursor : nil
        guard !next || (role == state.role && cursor != nil) else { return }
        state.role = role
        state.conversations = nil
        run { [transport] in
            let page = try await transport.conversations(source: source, role: role, cursor: cursor)
            return { self.state.conversations = page }
        }
    }

    public func select(_ item: CoreConversationItem, apply: @escaping (CoreRoleSelection) -> Void) {
        guard let source = state.source, !state.busy, let role = state.role,
              state.conversations?.items.contains(item) == true else { return }
        state.selecting = true
        run { [transport] in
            let candidate = try await transport.select(source: source, role: role, item: item)
            return { apply(candidate) }
        }
    }

    private func run(_ operation: @escaping @MainActor () async throws -> (@MainActor () -> Void)) {
        let token = UUID()
        lease = token
        state.busy = true
        state.error = nil
        changed(state)
        task = Task { [weak self] in
            do {
                let apply = try await operation()
                guard let self, self.lease == token else { return }
                self.state.busy = false
                self.state.selecting = false
                apply()
                guard self.lease == token else { return }
                self.changed(self.state)
            } catch {
                guard let self, self.lease == token else { return }
                self.state.busy = false
                self.state.selecting = false
                self.state.directory = nil
                self.state.role = nil
                self.state.conversations = nil
                self.state.error = (error as? CorePreviewError)?.code ?? "transport"
                self.changed(self.state)
            }
        }
    }
}
