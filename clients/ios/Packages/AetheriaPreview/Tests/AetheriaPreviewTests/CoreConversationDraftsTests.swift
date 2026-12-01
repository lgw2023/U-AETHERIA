import Foundation
import XCTest
@testable import AetheriaPreview

final class CoreConversationDraftsTests: XCTestCase {
    private func scope(_ number: Int, generation: String = "generation-1") -> CorePreviewScope {
        ConversationsFixtureValues.selected(ConversationsFixtureValues.identifier(number), generation: generation)
    }

    func testPreparedSwitchIsTransactionalAndRestoresExactPerConversationDraft() throws {
        let empty = CoreConversationDrafts()
        let first = try empty.preparingSwitch(from: scope(1), currentDraft: "原会话草稿 e\u{0301} 🌊", to: scope(2))
        XCTAssertEqual(empty.parkedCount, 0)
        XCTAssertEqual(first.vault.parkedCount, 1)
        XCTAssertEqual(first.draft, "")
        let back = try first.vault.preparingSwitch(from: scope(2), currentDraft: "另一份草稿", to: scope(1))
        XCTAssertEqual(first.vault.parkedCount, 1)
        XCTAssertEqual(back.draft, "原会话草稿 e\u{0301} 🌊")
        let second = try back.vault.preparingSwitch(from: scope(1), currentDraft: back.draft + " continued", to: scope(2))
        XCTAssertEqual(second.draft, "另一份草稿")
    }

    func testCoreGenerationChangeKeepsDraftButClearRemovesEveryParkedScope() throws {
        var vault = try CoreConversationDrafts().preparingSwitch(from: scope(1), currentDraft: "kept", to: scope(2)).vault
        let recovered = try vault.preparingSwitch(from: scope(2, generation: "new"), currentDraft: "", to: scope(1, generation: "new"))
        XCTAssertEqual(recovered.draft, "kept")
        vault.clear()
        XCTAssertEqual(vault.parkedCount, 0)
        XCTAssertEqual(try vault.preparingSwitch(from: scope(2), currentDraft: "", to: scope(1)).draft, "")
    }

    func testCapacityFailureDoesNotLoseCurrentOrParkedTextAndExistingTargetStillWorks() throws {
        var vault = CoreConversationDrafts()
        for value in 1...8 {
            vault = try vault.preparingSwitch(from: scope(value), currentDraft: "draft-\(value)", to: scope(value + 1)).vault
        }
        XCTAssertEqual(vault.parkedCount, 8)
        let saved = vault
        XCTAssertThrowsError(try vault.preparingSwitch(from: scope(9), currentDraft: "current-nine", to: scope(10))) {
            XCTAssertEqual($0 as? CoreConversationDraftError, .capacity)
        }
        XCTAssertEqual(vault, saved)
        let returnExisting = try vault.preparingSwitch(from: scope(9), currentDraft: "current-nine", to: scope(1))
        XCTAssertEqual(returnExisting.vault.parkedCount, 8)
        XCTAssertEqual(returnExisting.draft, "draft-1")
        let returnNine = try returnExisting.vault.preparingSwitch(from: scope(1), currentDraft: returnExisting.draft, to: scope(9))
        XCTAssertEqual(returnNine.draft, "current-nine")
    }

    func testEmptyCurrentDraftNeedsNoSlotAndSameConversationIsANoOp() throws {
        var vault = CoreConversationDrafts()
        for value in 1...8 {
            vault = try vault.preparingSwitch(from: scope(value), currentDraft: "draft-\(value)", to: scope(value + 1)).vault
        }
        let newEmpty = try vault.preparingSwitch(from: scope(9), currentDraft: "", to: scope(10))
        XCTAssertEqual(newEmpty.vault, vault)
        XCTAssertEqual(newEmpty.draft, "")
        let unchanged = try vault.preparingSwitch(from: scope(9), currentDraft: "same", to: scope(9, generation: "fresh"))
        XCTAssertEqual(unchanged.vault, vault)
        XCTAssertEqual(unchanged.draft, "same")
    }

    func testLimitUsesUnicodeScalarsAndPreservesWhitespaceWithoutTruncation() throws {
        let vault = CoreConversationDrafts()
        let allowed = String(repeating: "🌊", count: 4_000)
        let parked = try vault.preparingSwitch(from: scope(1), currentDraft: allowed, to: scope(2))
        XCTAssertEqual(try parked.vault.preparingSwitch(from: scope(2), currentDraft: "", to: scope(1)).draft, allowed)
        for text in [String(repeating: "🌊", count: 4_001), String(repeating: "e\u{0301}", count: 2_001)] {
            XCTAssertThrowsError(try vault.preparingSwitch(from: scope(1), currentDraft: text, to: scope(2))) {
                XCTAssertEqual($0 as? CoreConversationDraftError, .invalidDraft)
            }
        }
        let whitespace = try vault.preparingSwitch(from: scope(1), currentDraft: " \n ", to: scope(2))
        XCTAssertEqual(whitespace.vault.parkedCount, 1)
        XCTAssertEqual(try whitespace.vault.preparingSwitch(from: scope(2), currentDraft: "", to: scope(1)).draft, " \n ")
    }

    func testCrossAuthorityOrInvalidScopeCannotMoveDrafts() throws {
        let vault = CoreConversationDrafts()
        let base = scope(1)
        for target in [
            CorePreviewScope(bridgeID: "different", coreGeneration: base.coreGeneration, ownerID: base.ownerID,
                             characterID: base.characterID, conversationID: "second"),
            CorePreviewScope(bridgeID: base.bridgeID, coreGeneration: base.coreGeneration, ownerID: "different",
                             characterID: base.characterID, conversationID: "second"),
            CorePreviewScope(bridgeID: base.bridgeID, coreGeneration: base.coreGeneration, ownerID: base.ownerID,
                             characterID: "different", conversationID: "second"),
            CorePreviewScope(bridgeID: base.bridgeID, coreGeneration: base.coreGeneration, ownerID: base.ownerID,
                             characterID: base.characterID, conversationID: "invalid/id")
        ] {
            XCTAssertThrowsError(try vault.preparingSwitch(from: base, currentDraft: "kept", to: target)) {
                XCTAssertEqual($0 as? CoreConversationDraftError, .invalidScope)
            }
        }
        XCTAssertEqual(vault.parkedCount, 0)
    }
}
