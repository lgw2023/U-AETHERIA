import Foundation

/// Local preview states. These do not represent production pairing or credentials.
public enum PreviewConnection: String, Equatable, Sendable {
    case unpaired
    case online
    case offline
    case revoked
}

public struct PreviewHost: Equatable, Sendable, Identifiable {
    public let id: String
    public let name: String
}

public struct PreviewCharacter: Equatable, Sendable, Identifiable {
    public let id: String
    public let name: String
    public let summary: String
}

public enum PreviewMessageRole: String, Equatable, Sendable {
    case user
    case companion
}

public struct PreviewMessage: Equatable, Sendable, Identifiable {
    public let id: String
    public let role: PreviewMessageRole
    public let text: String
    public let createdAt: Date
}

public struct PreviewMemory: Equatable, Sendable, Identifiable {
    public let id: String
    public let title: String
    public let body: String
}

/// A receipt from the in-memory mock only; it proves no host or provider operation.
public struct PreviewReceipt: Equatable, Sendable, Identifiable {
    public let id: String
    public let sequence: Int
    public let messageID: String
    public let acceptedAt: Date
}

public enum PreviewSendResult: Equatable, Sendable {
    case sent(PreviewReceipt)
    case notConnected
    case noCharacter
    case emptyDraft
}

/// A deterministic, value-type state machine for the IOS-01 client preview.
///
/// Every value lives only in this instance. There is no disk, network, timer,
/// provider, permission request, or background work. The UI must explicitly call
/// `sendDraft()` or `beginStreamingDraft()`; reconnecting or loading sample data
/// never submits a draft. The separate IOS-03 controller validates callbacks.
public struct PreviewSession: Equatable, Sendable {
    public static let draftLimit = 4_000
    public static let messageLimit = 60
    public static let defaultReferenceDate = Date(timeIntervalSince1970: 1_735_689_600)

    public private(set) var connection: PreviewConnection = .unpaired
    public private(set) var host: PreviewHost?
    public private(set) var character: PreviewCharacter?
    public private(set) var messages: [PreviewMessage] = []
    public private(set) var memories: [PreviewMemory] = []
    public private(set) var draft = ""
    public private(set) var lastLoadedAt: Date?
    public private(set) var lastReceipt: PreviewReceipt?
    /// Accepted mock submissions since the most recent cache clear or reset.
    public private(set) var sentCount = 0

    private let referenceDate: Date
    private var clockTick = 0
    private var submissionSequence = 0
    private var pendingStreamingReceiptID: String?

    /// The reference date is synthetic. Successful load/send operations advance
    /// a logical clock by one second, so equal action sequences produce equal data.
    public init(referenceDate: Date = PreviewSession.defaultReferenceDate) {
        self.referenceDate = referenceDate
    }

    public var canEditDraft: Bool {
        connection == .online || connection == .offline
    }

    public var canSend: Bool {
        connection == .online && character != nil && !trimmedDraft.isEmpty
    }

    /// Draft text is separate from the cached sample snapshot.
    public var cacheIsEmpty: Bool {
        character == nil && messages.isEmpty && memories.isEmpty && lastLoadedAt == nil
    }

    /// Begin a fresh mock session. A revoked session requires an explicit reset.
    @discardableResult
    public mutating func connectMock() -> Bool {
        guard connection == .unpaired else { return false }
        connection = .online
        host = PreviewHost(id: "synthetic-host", name: "示例 Mac")
        return loadSampleCache()
    }

    @discardableResult
    public mutating func disconnect() -> Bool {
        guard connection == .online else { return false }
        connection = .offline
        return true
    }

    /// Reconnect changes connectivity only. It does not reload cache or send text.
    @discardableResult
    public mutating func reconnect() -> Bool {
        guard connection == .offline else { return false }
        connection = .online
        return true
    }

    /// Explicitly restore synthetic content after a cache clear. Existing content
    /// is never replaced, and any newly typed draft stays untouched.
    @discardableResult
    public mutating func loadSampleCache() -> Bool {
        guard connection == .online, cacheIsEmpty else { return false }
        character = PreviewCharacter(
            id: "synthetic-character",
            name: "示例伙伴",
            summary: "用于体验客户端的合成角色；角色舞台暂用占位。"
        )
        messages = [
            PreviewMessage(
                id: "synthetic-message-1",
                role: .user,
                text: "先看看这次客户端预览。",
                createdAt: referenceDate.addingTimeInterval(-2)
            ),
            PreviewMessage(
                id: "synthetic-message-2",
                role: .companion,
                text: "这是合成对话。你可以切换页面，或断开 Mock 连接试试保留草稿。",
                createdAt: referenceDate.addingTimeInterval(-1)
            )
        ]
        memories = [
            PreviewMemory(
                id: "synthetic-memory-1",
                title: "示例偏好",
                body: "合成记录：这位示例用户喜欢把计划分成小步骤。"
            ),
            PreviewMemory(
                id: "synthetic-memory-2",
                title: "示例共同经历",
                body: "合成记录：一起浏览过 Companion、Chat、Memories 和 Settings 四个页面。"
            )
        ]
        lastLoadedAt = advanceClock()
        return true
    }

    /// Bound drafts by extended grapheme clusters, without breaking emoji or
    /// combining characters. Unpaired and revoked sessions cannot retain drafts.
    @discardableResult
    public mutating func setDraft(_ text: String) -> Bool {
        guard canEditDraft else { return false }
        let bounded = String(text.prefix(Self.draftLimit))
        guard draft != bounded else { return false }
        draft = bounded
        return true
    }

    /// Accept one explicit mock submission. Rejected attempts leave all state
    /// unchanged; accepted text is trimmed and receives a fixed synthetic reply.
    @discardableResult
    public mutating func sendDraft() -> PreviewSendResult {
        acceptDraft(includeFixedReply: true)
    }

    /// Accept one explicit submission without inventing an assistant reply. The
    /// IOS-03 state machine owns its callback lease and final snapshot validation.
    /// This method reuses the single draft, user message and submission counter.
    @discardableResult
    public mutating func beginStreamingDraft() -> PreviewSendResult {
        acceptDraft(includeFixedReply: false)
    }

    /// Project an already validated, committed Mock reply into the shared cache.
    /// The caller must first validate the DialoguePreviewSession callback lease;
    /// preview receipt numbers alone are not cross-reset transport identities.
    @discardableResult
    public mutating func completeStreamingReply(receiptID: String, text: String) -> Bool {
        guard connection == .online, character != nil,
              let receipt = lastReceipt, receipt.id == receiptID,
              pendingStreamingReceiptID == receiptID,
              messages.contains(where: { $0.id == receipt.messageID && $0.role == .user }),
              text.utf8.count <= DialoguePreviewSession.partialByteLimit else { return false }
        let reply = PreviewMessage(
            id: "mock-companion-\(receipt.sequence)", role: .companion,
            text: text, createdAt: receipt.acceptedAt
        )
        if let existing = messages.firstIndex(where: { $0.id == reply.id }) {
            messages[existing] = reply
        } else {
            messages.append(reply)
        }
        trimMessages()
        pendingStreamingReceiptID = nil
        return true
    }

    private mutating func acceptDraft(includeFixedReply: Bool) -> PreviewSendResult {
        guard connection == .online else { return .notConnected }
        guard character != nil else { return .noCharacter }
        let text = trimmedDraft
        guard !text.isEmpty else { return .emptyDraft }

        submissionSequence += 1
        let sequence = submissionSequence
        let acceptedAt = advanceClock()
        let messageID = "mock-user-\(sequence)"
        let receipt = PreviewReceipt(
            id: "mock-receipt-\(sequence)",
            sequence: sequence,
            messageID: messageID,
            acceptedAt: acceptedAt
        )
        messages.append(PreviewMessage(
            id: messageID,
            role: .user,
            text: text,
            createdAt: acceptedAt
        ))
        if includeFixedReply {
            messages.append(PreviewMessage(
                id: "mock-companion-\(sequence)",
                role: .companion,
                text: "Mock 已收到第 \(sequence) 条预览消息。这是固定的合成回复，未发送到真实 Mac 或模型服务。",
                createdAt: acceptedAt
            ))
        }
        trimMessages()
        draft = ""
        lastReceipt = receipt
        pendingStreamingReceiptID = includeFixedReply ? nil : receipt.id
        sentCount += 1
        return .sent(receipt)
    }

    /// Clear every cached role/chat/memory value, the draft, and visible receipt.
    /// Keep the mock host/connection; reloading the sample requires a separate
    /// explicit action while online. IDs remain monotonic within this session.
    @discardableResult
    public mutating func clearCache() -> Bool {
        guard !cacheIsEmpty || !draft.isEmpty || lastReceipt != nil || sentCount != 0 else {
            return false
        }
        character = nil
        messages = []
        memories = []
        draft = ""
        lastLoadedAt = nil
        lastReceipt = nil
        pendingStreamingReceiptID = nil
        sentCount = 0
        return true
    }

    /// Simulate this client learning of revocation. Cached data becomes empty
    /// synchronously; it does not model wiping an unreachable remote device.
    @discardableResult
    public mutating func revoke() -> Bool {
        guard connection == .online || connection == .offline else { return false }
        clearCache()
        host = nil
        connection = .revoked
        return true
    }

    /// Explicitly discard the whole preview and return to its initial state.
    @discardableResult
    public mutating func reset() -> Bool {
        let initial = PreviewSession(referenceDate: referenceDate)
        guard self != initial else { return false }
        self = initial
        return true
    }

    private var trimmedDraft: String {
        draft.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private mutating func trimMessages() {
        if messages.count > Self.messageLimit {
            messages.removeFirst(messages.count - Self.messageLimit)
        }
    }

    private mutating func advanceClock() -> Date {
        clockTick += 1
        return referenceDate.addingTimeInterval(TimeInterval(clockTick))
    }
}
