import Foundation

public struct PersonaStamp: Codable, Equatable, Sendable {
    public let permissionVersion, anchorVersion, personaVersion, controlRevision, memoryRevision: Int
    var valid: Bool {
        [permissionVersion, anchorVersion, personaVersion].allSatisfy { $0 > 0 && $0 < Int.max }
            && controlRevision >= 0 && memoryRevision >= 0
    }
}

public struct PersonaValue: Codable, Equatable, Sendable {
    public let value, scene: String
    public init(value: String, scene: String) {
        self.value = value.trimmingCharacters(in: .whitespacesAndNewlines)
        self.scene = scene.trimmingCharacters(in: .whitespacesAndNewlines)
    }
    public var valid: Bool {
        // Python json.dumps uses ASCII escapes, including surrogate pairs, and spaced separators.
        var bytes = 26
        for text in [value, scene] {
            guard !text.isEmpty else { return false }
            for ch in text.unicodeScalars {
                guard ch.value >= 32 else { return false }
                switch ch.value {
                case 34, 92: bytes += 2
                case 32...126: bytes += 1
                case 127...65535: bytes += 6
                default: bytes += 12
                }
            }
        }
        return bytes <= 240
    }
}

public struct PersonaField: Decodable, Identifiable, Sendable {
    public let id, fieldGroup, mutability, valueSchema, provenancePolicy: String
    public let evidenceRequirements, version: Int
    public let locked, writable: Bool
    public var editable: Bool {
        writable && ["core", "trait"].contains(fieldGroup)
            && ["auto_with_evidence", "user_only", "review_only"].contains(mutability)
    }
}

public struct PersonaDifference: Decodable, Sendable {
    public let fieldId: String
    public let before, after: PersonaValue?
}

public struct PersonaVersion: Decodable, Identifiable, Sendable {
    public var id: Int { version }
    public let version, createdAt: Int
    public let action: String
    public let parentVersion, restoredFrom: Int?
    public let candidateId: String?
}

public struct PersonaDocument: Decodable, Sendable {
    public let version: Int
    public let paused: Bool
    public let fields: [String: PersonaValue]
    public let fieldSchema: [PersonaField]
    public let fieldOrigins: [String: Int]
    public let fieldChanges: [PersonaDifference]?
    public let reason: String?
    public let evidenceRefs: [PersonaEvidence]?
    public let restoredFrom: Int?
}

public struct PersonaEvidence: Decodable, Identifiable, Sendable {
    public var id: String { evidenceId }
    public let memoryId, evidenceId, sourceEventId, conversationId, turnId, actorId,
        authorizedBy: String
    public let memoryVersion, occurredAt, receivedAt: Int
    public let previewNumber: Int?
    public let modelCited: Bool?
    public let quote, content: String?
}

public struct PersonaCandidate: Decodable, Identifiable, Sendable {
    public let id, fieldId, status, evidenceState, extractor: String
    public let version, basePersonaVersion: Int
    public let edited, locked: Bool
    public let before, after: PersonaValue?
    public let reason: String?
    public let evidenceRefs: [PersonaEvidence]?
}

public enum PersonaChange: Equatable, Sendable {
    case edit(String, PersonaValue?)
    case lock(String, Bool)
    case pause(Bool)
    case rollback(Int)
    case accept(String, Int)
    case reject(String, Int)
    case editCandidate(String, Int, PersonaValue)

    public var action: String {
        switch self {
        case .edit: "edit"
        case .lock: "lock"
        case .pause: "pause"
        case .rollback: "rollback"
        case .accept: "accept"
        case .reject: "reject"
        case .editCandidate: "edit_candidate"
        }
    }
    var candidateVersion: Int? {
        switch self {
        case .accept(_, let v), .reject(_, let v), .editCandidate(_, let v, _): v
        default: nil
        }
    }
    func fields(version: Int) -> [String: Any] {
        var body: [String: Any] = ["action": action, "expected_persona_version": version]
        switch self {
        case .edit(let field, let value):
            body["field_id"] = field
            body["value"] = value.map { ["value": $0.value, "scene": $0.scene] } as Any? ?? NSNull()
        case .lock(let field, let locked):
            body["field_id"] = field
            body["locked"] = locked
        case .pause(let paused): body["paused"] = paused
        case .rollback(let target): body["target_version"] = target
        case .accept(let id, _), .reject(let id, _), .editCandidate(let id, _, _):
            body["candidate_id"] = id
            body["expected_candidate_version"] = candidateVersion
            if case .editCandidate(_, _, let value) = self {
                body["value"] = ["value": value.value, "scene": value.scene]
            }
        }
        return body
    }
}

public struct PersonaCommand: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let key: String
    public let stamp: PersonaStamp
    public let change: PersonaChange
}
public enum PersonaOutcome: String, Sendable {
    case committed, unknown
    case notCommitted = "not_committed"
}
public struct PersonaReceipt: Decodable, Sendable {
    public let action: String
    public let version, controlRevision: Int
    public let status: String?
    public let candidateVersion: Int?
}

public struct PersonaCursor: Sendable {
    let scope: CorePreviewScope
    let stamp: PersonaStamp
    let route, binding: String
    let position: String
}

public struct PersonaPage<Row: Sendable>: Sendable {
    public let items: [Row]
    public let next: PersonaCursor?
}
