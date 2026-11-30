import XCTest
@testable import AetheriaPreview

final class AvatarPreviewSessionTests: XCTestCase {
    private var visible: AvatarPreviewSession.Context {
        AvatarPreviewSession.Context(
            sourceID: "synthetic-avatar", hasCharacter: true, isVisible: true
        )
    }

    func testInitialStateCannotRenderRetryOrAcceptUnsolicitedReceipts() {
        var session = AvatarPreviewSession()
        let before = session

        XCTAssertNil(session.request)
        XCTAssertEqual(session.phase, .placeholder(.noCharacter))
        XCTAssertFalse(session.retry())
        XCTAssertFalse(session.receiveFirstFrame(generation: 0))
        XCTAssertFalse(session.fail(generation: 0, reason: .loadFailed))
        XCTAssertEqual(session, before)
    }

    func testOnlyCurrentFirstFrameCanCompleteLoadingExactlyOnce() throws {
        var session = AvatarPreviewSession(context: visible)
        let request = try XCTUnwrap(session.request)

        XCTAssertEqual(session.phase, .loading)
        XCTAssertEqual(request.mode, .animated)
        XCTAssertEqual(request.id, request.generation)
        XCTAssertFalse(session.receiveFirstFrame(generation: request.generation + 1))
        XCTAssertEqual(session.phase, .loading)
        XCTAssertTrue(session.receiveFirstFrame(generation: request.generation))
        XCTAssertEqual(session.phase, .displayed)
        let displayed = session
        XCTAssertFalse(session.receiveFirstFrame(generation: request.generation))
        XCTAssertFalse(session.retry())
        XCTAssertEqual(session, displayed)
    }

    func testRepeatedContextUpdatesPreserveTheCurrentRenderer() throws {
        var session = AvatarPreviewSession(context: visible)
        let request = try XCTUnwrap(session.request)

        for _ in 0..<20 { session.update(visible) }
        XCTAssertEqual(session.request, request)
        XCTAssertEqual(session.phase, .loading)
        session.receiveFirstFrame(generation: request.generation)
        for _ in 0..<20 { session.update(visible) }
        XCTAssertEqual(session.request, request)
        XCTAssertEqual(session.phase, .displayed)
        XCTAssertEqual(session.generation, request.generation)
    }

    func testLeavingPageDuringLoadInvalidatesItsPendingFirstFrame() throws {
        var session = AvatarPreviewSession(context: visible)
        let pending = try XCTUnwrap(session.request)
        var hidden = visible
        hidden.isVisible = false

        session.update(hidden)

        XCTAssertNil(session.request)
        XCTAssertEqual(session.phase, .placeholder(.inactive))
        let suspended = session
        XCTAssertFalse(session.receiveFirstFrame(generation: pending.generation))
        XCTAssertFalse(session.fail(generation: pending.generation, reason: .loadFailed))
        XCTAssertFalse(session.retry())
        XCTAssertEqual(session, suspended)
    }

    func testForegroundAndPageReturnsRebuildWithoutReusingPriorLifetimes() throws {
        var session = AvatarPreviewSession(context: visible)
        var retired: [UInt64] = []
        var hidden = visible
        hidden.isVisible = false

        for _ in 0..<8 {
            let current = try XCTUnwrap(session.request)
            XCTAssertTrue(session.receiveFirstFrame(generation: current.generation))
            retired.append(current.generation)
            session.update(hidden)
            XCTAssertNil(session.request)
            session.update(visible)
            let replacement = try XCTUnwrap(session.request)
            XCTAssertGreaterThan(replacement.generation, current.generation)
            XCTAssertEqual(session.phase, .loading)
            for generation in retired {
                XCTAssertFalse(session.receiveFirstFrame(generation: generation))
                XCTAssertFalse(session.fail(generation: generation, reason: .webProcessTerminated))
            }
            XCTAssertEqual(session.request, replacement)
        }
    }

    func testClearingRevokingOrResettingCharacterCannotBeUndoneByOldCallbacks() throws {
        var session = AvatarPreviewSession(context: visible)
        let original = try XCTUnwrap(session.request)
        session.receiveFirstFrame(generation: original.generation)
        var cleared = visible
        cleared.hasCharacter = false

        session.update(cleared)
        XCTAssertNil(session.request)
        XCTAssertEqual(session.phase, .placeholder(.noCharacter))
        cleared.reduceMotion = true
        session.update(cleared)
        XCTAssertNil(session.request)
        XCTAssertFalse(session.receiveFirstFrame(generation: original.generation))
        XCTAssertFalse(session.retry())

        session.update(visible)
        let reloaded = try XCTUnwrap(session.request)
        XCTAssertGreaterThan(reloaded.generation, original.generation)
        XCTAssertEqual(session.phase, .loading)
        XCTAssertFalse(session.receiveFirstFrame(generation: original.generation))
    }

    func testMissingAndEmptySourcesUsePlaceholderWithoutCreatingRenderer() {
        let sources: [String?] = [nil, ""]
        for source in sources {
            var context = visible
            context.sourceID = source
            var session = AvatarPreviewSession(context: context)

            XCTAssertNil(session.request)
            XCTAssertEqual(session.phase, .placeholder(.noSource))
            XCTAssertEqual(session.generation, 0)
            XCTAssertFalse(session.retry())
        }
    }

    func testRemovingSourceReleasesTheDisplayedRendererAndRejectsItsEvents() throws {
        var session = AvatarPreviewSession(context: visible)
        let original = try XCTUnwrap(session.request)
        session.receiveFirstFrame(generation: original.generation)
        var missing = visible
        missing.sourceID = nil

        session.update(missing)

        XCTAssertNil(session.request)
        XCTAssertEqual(session.phase, .placeholder(.noSource))
        XCTAssertFalse(session.receiveFirstFrame(generation: original.generation))
        XCTAssertFalse(session.fail(generation: original.generation, reason: .loadFailed))
        session.update(visible)
        XCTAssertGreaterThan(try XCTUnwrap(session.request).generation, original.generation)
        XCTAssertEqual(session.phase, .loading)
    }

    func testResourceReplacementRejectsBothOldSuccessAndOldFailure() throws {
        var session = AvatarPreviewSession(context: visible)
        let original = try XCTUnwrap(session.request)
        var replacement = visible
        replacement.sourceID = "synthetic-avatar-replacement"

        session.update(replacement)

        let pending = try XCTUnwrap(session.request)
        XCTAssertEqual(pending.sourceID, "synthetic-avatar-replacement")
        XCTAssertGreaterThan(pending.generation, original.generation)
        XCTAssertFalse(session.receiveFirstFrame(generation: original.generation))
        XCTAssertFalse(session.fail(generation: original.generation, reason: .loadFailed))
        XCTAssertEqual(session.phase, .loading)
        XCTAssertTrue(session.receiveFirstFrame(generation: pending.generation))
    }

    func testEachStaticPolicyRequiresAStaticFirstFrameAndNewGenerationOnResume() throws {
        let flags: [WritableKeyPath<AvatarPreviewSession.Context, Bool>] = [
            \.reduceMotion, \.lowPower, \.thermalLimited, \.userPaused
        ]
        for flag in flags {
            var session = AvatarPreviewSession(context: visible)
            let animated = try XCTUnwrap(session.request)
            session.receiveFirstFrame(generation: animated.generation)
            var stopped = visible
            stopped[keyPath: flag] = true

            session.update(stopped)

            let still = try XCTUnwrap(session.request)
            XCTAssertEqual(still.mode, .staticFrame)
            XCTAssertGreaterThan(still.generation, animated.generation)
            XCTAssertEqual(session.phase, .loading)
            XCTAssertFalse(session.receiveFirstFrame(generation: animated.generation))
            XCTAssertTrue(session.receiveFirstFrame(generation: still.generation))
            session.update(visible)
            let resumed = try XCTUnwrap(session.request)
            XCTAssertEqual(resumed.mode, .animated)
            XCTAssertGreaterThan(resumed.generation, still.generation)
            XCTAssertEqual(session.phase, .loading)
        }
    }

    func testOverlappingStaticPoliciesDoNotRestartOrPrematurelyResumeAnimation() throws {
        var context = visible
        context.reduceMotion = true
        var session = AvatarPreviewSession(context: context)
        let still = try XCTUnwrap(session.request)
        session.receiveFirstFrame(generation: still.generation)

        context.lowPower = true
        session.update(context)
        context.reduceMotion = false
        session.update(context)
        context.userPaused = true
        session.update(context)
        context.lowPower = false
        session.update(context)

        XCTAssertEqual(session.request, still)
        XCTAssertEqual(session.phase, .displayed)
        context.userPaused = false
        session.update(context)
        XCTAssertEqual(session.request?.mode, .animated)
        XCTAssertGreaterThan(try XCTUnwrap(session.request).generation, still.generation)
    }

    func testStaticPoliciesWhileInactiveNeverCreateBackgroundWork() {
        var context = visible
        context.isVisible = false
        var session = AvatarPreviewSession(context: context)
        context.reduceMotion = true
        context.lowPower = true
        context.thermalLimited = true
        context.userPaused = true
        session.update(context)

        XCTAssertNil(session.request)
        XCTAssertEqual(session.generation, 0)
        XCTAssertEqual(session.phase, .placeholder(.inactive))
        session.update(visible)
        XCTAssertEqual(session.request?.mode, .animated)
        XCTAssertEqual(session.phase, .loading)
    }

    func testFailureReleasesResourcesAndRepeatedUpdatesCannotRetry() throws {
        var context = visible
        context.reduceMotion = true
        var session = AvatarPreviewSession(context: context)
        let pending = try XCTUnwrap(session.request)

        XCTAssertTrue(session.fail(generation: pending.generation, reason: .firstFrameTimeout))
        XCTAssertNil(session.request)
        XCTAssertEqual(session.phase, .failed(.firstFrameTimeout))
        for _ in 0..<20 { session.update(context) }
        // A second static reason changes context but not the requested mode.
        context.lowPower = true
        session.update(context)
        XCTAssertNil(session.request)
        XCTAssertEqual(session.generation, pending.generation)
        XCTAssertEqual(session.phase, .failed(.firstFrameTimeout))
        let failed = session
        XCTAssertFalse(session.receiveFirstFrame(generation: pending.generation))
        XCTAssertFalse(session.fail(generation: pending.generation, reason: .loadFailed))
        XCTAssertEqual(session, failed)
    }

    func testExplicitRetryCreatesFreshRequestAndRejectsOldCallbacks() throws {
        var session = AvatarPreviewSession(context: visible)
        let original = try XCTUnwrap(session.request)
        session.fail(generation: original.generation, reason: .loadFailed)

        XCTAssertTrue(session.retry())

        let retry = try XCTUnwrap(session.request)
        XCTAssertGreaterThan(retry.generation, original.generation)
        XCTAssertEqual(retry.sourceID, original.sourceID)
        XCTAssertEqual(retry.mode, original.mode)
        XCTAssertEqual(session.phase, .loading)
        XCTAssertFalse(session.retry())
        XCTAssertFalse(session.receiveFirstFrame(generation: original.generation))
        XCTAssertFalse(session.fail(generation: original.generation, reason: .loadFailed))
        XCTAssertTrue(session.receiveFirstFrame(generation: retry.generation))
    }

    func testWebProcessFailureAfterDisplayIsLatchedUntilExplicitRecovery() throws {
        var session = AvatarPreviewSession(context: visible)
        let displayed = try XCTUnwrap(session.request)
        session.receiveFirstFrame(generation: displayed.generation)

        XCTAssertTrue(session.fail(generation: displayed.generation, reason: .webProcessTerminated))
        session.update(visible)
        XCTAssertNil(session.request)
        XCTAssertEqual(session.phase, .failed(.webProcessTerminated))
        XCTAssertFalse(session.receiveFirstFrame(generation: displayed.generation))
        XCTAssertTrue(session.retry())
        XCTAssertEqual(session.phase, .loading)
    }

    func testLeavingFailedContextAllowsNewVisibleLifetimeButNotHiddenRetry() throws {
        var session = AvatarPreviewSession(context: visible)
        let original = try XCTUnwrap(session.request)
        session.fail(generation: original.generation, reason: .invalidMessage)
        var hidden = visible
        hidden.isVisible = false

        session.update(hidden)

        XCTAssertEqual(session.phase, .placeholder(.inactive))
        XCTAssertFalse(session.retry())
        session.update(visible)
        XCTAssertGreaterThan(try XCTUnwrap(session.request).generation, original.generation)
        XCTAssertEqual(session.phase, .loading)
    }

    func testDifferentResourceOrModeCanReplaceAFailedIntent() throws {
        var session = AvatarPreviewSession(context: visible)
        let original = try XCTUnwrap(session.request)
        session.fail(generation: original.generation, reason: .loadFailed)
        var changed = visible
        changed.sourceID = "synthetic-fallback"
        session.update(changed)
        let replacement = try XCTUnwrap(session.request)
        XCTAssertGreaterThan(replacement.generation, original.generation)
        XCTAssertEqual(session.phase, .loading)

        session.fail(generation: replacement.generation, reason: .loadFailed)
        changed.reduceMotion = true
        session.update(changed)
        let still = try XCTUnwrap(session.request)
        XCTAssertEqual(still.mode, .staticFrame)
        XCTAssertGreaterThan(still.generation, replacement.generation)
    }
}
