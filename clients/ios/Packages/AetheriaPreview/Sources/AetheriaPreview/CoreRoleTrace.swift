import Foundation

/// Simulator and probe evidence from the decoded DTOs. Only instantiated by an
/// explicit evidence launch. Overflow invalidates the trace instead of truncating it.
public final class CoreRoleTrace: @unchecked Sendable {
    private let lock = NSLock()
    private var rows: [Data] = []
    private var overflow = false
    public init() {}
    public func append(_ row: Data) {
        lock.lock()
        defer { lock.unlock() }
        if rows.count < 256 { rows.append(row) } else { overflow = true }
    }

    public func json() throws -> String {
        lock.lock()
        defer { lock.unlock() }
        guard !overflow else { throw CorePreviewError.responseTooLarge }
        return "[" + rows.map { String(decoding: $0, as: UTF8.self) }.joined(separator: ",") + "]"
    }
}
