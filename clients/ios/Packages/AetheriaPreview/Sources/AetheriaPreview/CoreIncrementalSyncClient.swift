import Combine
import Foundation

/// Coordinates incremental delta pagination, resync_required snapshot recovery,
/// and D31 rollback_detected safety halting for one paired iOS receiver.
@MainActor
public final class CoreIncrementalSyncClient: ObservableObject {
    @Published public private(set) var projection = CoreSyncReceiverProjection()
    @Published public private(set) var rollbackBlocked = false
    @Published public private(set) var lastAckStatus: String?
    @Published public private(set) var lastErrorCode: String?

    private let transport: CoreIncrementalSyncTransporting
    private let pairingID: String
    private let pageSize: Int
    private var scope: CorePreviewScope?
    private var lease: UInt64 = 0

    public init(transport: CoreIncrementalSyncTransporting, pairingID: String, pageSize: Int = 16) {
        self.transport = transport
        self.pairingID = pairingID
        self.pageSize = min(32, max(1, pageSize))
    }

    public func bind(_ nextScope: CorePreviewScope?) {
        lease &+= 1
        scope = nextScope
        projection = CoreSyncReceiverProjection()
        rollbackBlocked = false
        lastAckStatus = nil
        lastErrorCode = nil
    }

    /// Test/restoration hook loading a previously persisted projection snapshot.
    public func restoreLocalProjection(_ saved: CoreSyncReceiverProjection) {
        lease &+= 1
        projection = saved
        rollbackBlocked = false
        lastErrorCode = nil
    }

    public func syncOnce(allowExplicitResync: Bool = false) async {
        guard let activeScope = scope, activeScope.valid else {
            lastErrorCode = "invalid_configuration"
            return
        }
        if rollbackBlocked && !allowExplicitResync {
            return
        }
        let activeLease = lease
        do {
            if projection.cursor == nil || allowExplicitResync {
                let lp = try projection.localProgress()
                let snap = try await transport.snapshot(
                    scope: activeScope,
                    pairingID: pairingID,
                    localProgress: lp,
                    allowResync: allowExplicitResync)
                guard activeLease == lease else { return }
                try projection.applySnapshot(snap, scope: activeScope, pairingID: pairingID)
                rollbackBlocked = false
            } else {
                try await pullIncrementalLoop(scope: activeScope, activeLease: activeLease)
            }
            guard activeLease == lease else { return }
            let receipt = try await transport.acknowledge(
                scope: activeScope,
                pairingID: pairingID,
                confirmedSeq: projection.confirmedSeq,
                stateDigest: projection.computeStateDigest())
            guard activeLease == lease else { return }
            lastAckStatus = receipt.status
            lastErrorCode = nil
        } catch let error as CorePreviewError {
            guard activeLease == lease else { return }
            if error.code == "rollback_detected" {
                rollbackBlocked = true
            }
            lastErrorCode = error.code
        } catch {
            guard activeLease == lease else { return }
            lastErrorCode = "invalid_response"
        }
    }

    private func pullIncrementalLoop(scope: CorePreviewScope, activeLease: UInt64) async throws {
        var safetyBudget = 256
        while safetyBudget > 0 {
            safetyBudget -= 1
            guard let cursor = projection.cursor,
                let lp = try projection.localProgress()
            else { return }
            do {
                let page = try await transport.page(
                    scope: scope,
                    pairingID: pairingID,
                    cursor: cursor,
                    limit: pageSize,
                    localProgress: lp)
                guard activeLease == lease else { return }
                try projection.applyPage(page, scope: scope, pairingID: pairingID)
                if !page.hasMore {
                    return
                }
            } catch let error as CorePreviewError where error.code == "resync_required" {
                guard activeLease == lease else { return }
                let snap = try await transport.snapshot(
                    scope: scope,
                    pairingID: pairingID,
                    localProgress: lp,
                    allowResync: false)
                guard activeLease == lease else { return }
                try projection.applySnapshot(snap, scope: scope, pairingID: pairingID)
                return
            }
        }
        throw CorePreviewError.invalidResponse
    }
}
