import Foundation

public enum CoreConversationDraftError: Error, Equatable, Sendable {
    case invalidScope, invalidDraft, capacity
    public var code: String {
        switch self {
        case .invalidScope: return "invalid_configuration"
        case .invalidDraft: return "invalid_draft"
        case .capacity: return "draft_capacity_reached"
        }
    }
}

public struct CoreConversationDraftTransition: Equatable, Sendable {
    public let vault: CoreConversationDrafts
    public let draft: String
}

/// The current draft stays in the UI; this vault owns at most eight other
/// nonempty drafts. A prepared transition is committed only after selection.
public struct CoreConversationDrafts: Equatable, Sendable {
    public static let maximumParked = 8
    public static let maximumScalars = 4_000
    private struct Key: Hashable, Sendable {
        let bridge: String
        let owner: String
        let character: String
        let conversation: String
        init(_ scope: CorePreviewScope) {
            bridge = scope.bridgeID
            owner = scope.ownerID
            character = scope.characterID
            conversation = scope.conversationID
        }
    }
    private var parked: [Key: String] = [:]
    public var parkedCount: Int { parked.count }
    public init() {}
    public mutating func clear() { parked.removeAll(keepingCapacity: false) }

    /// First removes the target draft, then parks the old one. Returning to an
    /// existing draft therefore works at capacity without evicting user text.
    public func preparingSwitch(from source: CorePreviewScope, currentDraft: String,
                                to target: CorePreviewScope) throws -> CoreConversationDraftTransition {
        guard source.valid, target.valid, source.bridgeID == target.bridgeID,
              source.ownerID == target.ownerID, source.characterID == target.characterID
        else { throw CoreConversationDraftError.invalidScope }
        return try preparingTransition(from: source, currentDraft: currentDraft, to: target)
    }

    public func preparingSelection(_ selected: CoreRoleSelection, from source: CorePreviewScope,
                                   currentDraft: String) throws -> CoreConversationDraftTransition {
        guard source.valid, selected.source == source, selected.scope.valid, selected.role.ownerID == source.ownerID
        else { throw CoreConversationDraftError.invalidScope }
        return try preparingTransition(from: source, currentDraft: currentDraft, to: selected.scope)
    }

    private func preparingTransition(from source: CorePreviewScope, currentDraft: String,
                                     to target: CorePreviewScope) throws -> CoreConversationDraftTransition {
        guard currentDraft.unicodeScalars.count <= Self.maximumScalars else { throw CoreConversationDraftError.invalidDraft }
        let from = Key(source), to = Key(target)
        guard from != to else { return .init(vault: self, draft: currentDraft) }
        var candidate = self
        let restored = candidate.parked.removeValue(forKey: to) ?? ""
        candidate.parked.removeValue(forKey: from)
        if !currentDraft.isEmpty { candidate.parked[from] = currentDraft }
        guard candidate.parked.count <= Self.maximumParked else { throw CoreConversationDraftError.capacity }
        return .init(vault: candidate, draft: restored)
    }
}
