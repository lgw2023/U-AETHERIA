import Foundation
import XCTest
@testable import AetheriaPreview

final class LocalPortraitFeedbackTests: XCTestCase {
    func testRequiresAnAvailablePortraitAndAnExplicitAction() {
        var feedback = LocalPortraitFeedback()
        XCTAssertTrue(feedback.isEnabled)
        XCTAssertNil(feedback.activeToken)
        XCTAssertNil(feedback.begin(isAvailable: false))
        XCTAssertNil(feedback.activeToken)
    }

    func testRepeatedTapsCoalesceAndOnlyCurrentTokenCompletes() throws {
        var feedback = LocalPortraitFeedback()
        let token = try XCTUnwrap(feedback.begin(isAvailable: true))
        for _ in 0..<100 { XCTAssertNil(feedback.begin(isAvailable: true)) }
        XCTAssertFalse(feedback.finish(UUID()))
        XCTAssertEqual(feedback.activeToken, token)
        XCTAssertTrue(feedback.finish(token))
        XCTAssertFalse(feedback.finish(token))
        XCTAssertNil(feedback.activeToken)
    }

    func testRetirementRejectsLateCompletionAndDoesNotStartAnotherResponse() throws {
        var feedback = LocalPortraitFeedback()
        let old = try XCTUnwrap(feedback.begin(isAvailable: true))
        feedback.retire()
        feedback.retire()
        XCTAssertNil(feedback.activeToken)
        XCTAssertFalse(feedback.finish(old))
        let next = try XCTUnwrap(feedback.begin(isAvailable: true))
        XCTAssertNotEqual(next, old)
        XCTAssertFalse(feedback.finish(old))
        XCTAssertEqual(feedback.activeToken, next)
        XCTAssertTrue(feedback.finish(next))
    }

    func testPauseSurvivesRetirementAndResumeRequiresAnotherTap() throws {
        var feedback = LocalPortraitFeedback()
        let old = try XCTUnwrap(feedback.begin(isAvailable: true))
        feedback.setEnabled(false)
        XCTAssertNil(feedback.activeToken)
        feedback.retire()
        XCTAssertFalse(feedback.isEnabled)
        XCTAssertNil(feedback.begin(isAvailable: true))
        feedback.setEnabled(true)
        XCTAssertNil(feedback.activeToken)
        XCTAssertFalse(feedback.finish(old))
        let next = try XCTUnwrap(feedback.begin(isAvailable: true))
        XCTAssertNotEqual(old, next)
        XCTAssertTrue(feedback.finish(next))
    }

    func testRepeatedLifecycleTransitionsNeverReuseAnActiveToken() throws {
        var feedback = LocalPortraitFeedback()
        var retired = Set<UUID>()
        for _ in 0..<100 {
            let token = try XCTUnwrap(feedback.begin(isAvailable: true))
            XCTAssertTrue(retired.insert(token).inserted)
            feedback.retire()
            for old in retired { XCTAssertFalse(feedback.finish(old)) }
            XCTAssertNil(feedback.activeToken)
            XCTAssertNil(feedback.begin(isAvailable: false))
        }
    }
}
