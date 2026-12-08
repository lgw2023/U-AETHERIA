import CoreGraphics
import Darwin
import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest
@testable import AetheriaPreview

final class LocalPortraitStorageTests: XCTestCase {
    private struct Files {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        var directory: URL { root.appendingPathComponent("LocalPortrait") }
        var record: URL { directory.appendingPathComponent("portrait.png") }
        var stage: URL { directory.appendingPathComponent("portrait.pending") }
        var source: URL { root.appendingPathComponent("Private name.jpg") }
    }

    func testMissingRecordIsEmptyWithoutCreatingDirectory() async throws {
        let files = Files()
        let store = LocalPortraitStorage(directory: files.directory)
        let image = try await store.restore(protectedDataAvailable: true)
        XCTAssertNil(image)
        XCTAssertFalse(FileManager.default.fileExists(atPath: files.root.path))
    }

    func testTransparentPNGPreservesPixelsAndAspectAcrossStoreInstances() async throws {
        let files = isolatedFiles()
        let input = try fixture(alpha: true)
        let store = LocalPortraitStorage(directory: files.directory)
        try await store.save(input, protectedDataAvailable: true)
        let newStore = LocalPortraitStorage(directory: files.directory)
        let recovered = try await restore(newStore)
        XCTAssertEqual(recovered.width, 96)
        XCTAssertEqual(recovered.height, 48)
        XCTAssertEqual(rgba(recovered), rgba(input))
        XCTAssertEqual(rgba(recovered).last, 0)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: files.directory.path), ["portrait.png"])
        for url in [files.directory, files.record] {
            XCTAssertEqual(try url.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup, true)
        }
    }

    func testOrientedJPEGRestoresPixelsWithoutOriginalNameOrMetadata() async throws {
        let files = isolatedFiles()
        try FileManager.default.createDirectory(at: files.root, withIntermediateDirectories: false)
        let original = try jpeg()
        try original.write(to: files.source)
        let source = try XCTUnwrap(CGImageSourceCreateWithData(original as CFData, nil))
        let originalProperties = try XCTUnwrap(CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String: Any])
        XCTAssertNotNil(originalProperties[kCGImagePropertyGPSDictionary as String])
        XCTAssertNotNil(originalProperties[kCGImagePropertyExifDictionary as String])
        let input = try await LocalPortraitLoader().load(files.source)
        let store = LocalPortraitStorage(directory: files.directory)
        try await store.save(input, protectedDataAvailable: true)
        let recovered = try await restore(LocalPortraitStorage(directory: files.directory))
        XCTAssertEqual(recovered.width, 48)
        XCTAssertEqual(recovered.height, 96)
        XCTAssertEqual(rgba(recovered), rgba(input))
        XCTAssertEqual(try Data(contentsOf: files.source), original)
        let bytes = try Data(contentsOf: files.record)
        XCTAssertTrue(bytes.starts(with: [137, 80, 78, 71, 13, 10, 26, 10]))
        XCTAssertLessThanOrEqual(bytes.count, LocalPortraitLoader.byteLimit)
        XCTAssertNil(bytes.range(of: Data("private fixture".utf8)))
        XCTAssertNil(bytes.range(of: Data(files.source.lastPathComponent.utf8)))
        let persisted = try XCTUnwrap(CGImageSourceCreateWithData(bytes as CFData, nil))
        XCTAssertEqual(CGImageSourceGetCount(persisted), 1)
        let properties = try XCTUnwrap(CGImageSourceCopyPropertiesAtIndex(persisted, 0, nil) as? [String: Any])
        for key in [kCGImagePropertyExifDictionary, kCGImagePropertyGPSDictionary, kCGImagePropertyTIFFDictionary,
                    kCGImagePropertyOrientation] {
            XCTAssertNil(properties[key as String])
        }
    }

    func testReplacementHasOneRecordAndNoHistory() async throws {
        let files = isolatedFiles()
        let store = LocalPortraitStorage(directory: files.directory)
        try await store.save(fixture(alpha: true), protectedDataAvailable: true)
        let old = try Data(contentsOf: files.record)
        let new = try fixture(alpha: false)
        try await store.save(new, protectedDataAvailable: true)
        XCTAssertNotEqual(try Data(contentsOf: files.record), old)
        let restored = try await restore(store)
        XCTAssertEqual(rgba(restored), rgba(new))
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: files.directory.path), ["portrait.png"])
    }

    func testNoSpaceBeforeWriteLeavesOldRecord() async throws {
        try await verifyFailedReplacement(at: .write, errno: .ENOSPC)
    }

    func testCommitPermissionFailureLeavesOldRecordAndRemovesStage() async throws {
        try await verifyFailedReplacement(at: .commit, errno: .EACCES)
    }

    func testRejectsCorruptTruncatedAndOversizedRecords() async throws {
        let files = isolatedFiles()
        let store = LocalPortraitStorage(directory: files.directory)
        try await store.save(fixture(alpha: true), protectedDataAvailable: true)
        let good = try Data(contentsOf: files.record)
        var corrupt = good
        corrupt[corrupt.count - 13] ^= 1
        for bytes in [corrupt, Data(good.dropLast()), try jpeg()] {
            try bytes.write(to: files.record)
            await expect(.invalid) { _ = try await store.restore(protectedDataAvailable: true) }
        }
        try Data(count: LocalPortraitLoader.byteLimit + 1).write(to: files.record)
        await expect(.tooLarge) { _ = try await store.restore(protectedDataAvailable: true) }
        let oversizedEdge = try fixture(alpha: true, width: 2049)
        try encode(oversizedEdge, type: .png).write(to: files.record)
        await expect(.tooLarge) { _ = try await store.restore(protectedDataAvailable: true) }
        await expect(.tooLarge) { try await store.save(oversizedEdge, protectedDataAvailable: true) }
    }

    func testOnlyOwnedStageIsCleanedAfterAnInterruptedWrite() async throws {
        let files = isolatedFiles()
        try FileManager.default.createDirectory(at: files.directory, withIntermediateDirectories: true)
        let unrelated = files.directory.appendingPathComponent("unrelated")
        try Data([7]).write(to: unrelated)
        let input = try fixture(alpha: true)
        try encode(input, type: .png).write(to: files.stage)
        let store = LocalPortraitStorage(directory: files.directory)
        let missing = try await store.restore(protectedDataAvailable: true)
        XCTAssertNil(missing)
        XCTAssertFalse(FileManager.default.fileExists(atPath: files.stage.path))
        try await store.save(input, protectedDataAvailable: true)
        let old = try Data(contentsOf: files.record)
        try encode(fixture(alpha: false), type: .png).write(to: files.stage)
        _ = try await restore(LocalPortraitStorage(directory: files.directory))
        XCTAssertEqual(try Data(contentsOf: files.record), old)
        XCTAssertFalse(FileManager.default.fileExists(atPath: files.stage.path))
        try await store.clear(protectedDataAvailable: true)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: files.directory.path), ["unrelated"])
    }

    func testDoesNotFollowLinksToExternalRecordsOrDirectories() async throws {
        let files = isolatedFiles()
        try FileManager.default.createDirectory(at: files.directory, withIntermediateDirectories: true)
        let outside = try encode(fixture(alpha: true), type: .png)
        try outside.write(to: files.source)
        let manager = FileManager.default
        try manager.createSymbolicLink(at: files.record, withDestinationURL: files.source)
        let store = LocalPortraitStorage(directory: files.directory)
        await expect(.unreadable) { _ = try await store.restore(protectedDataAvailable: true) }
        try await store.clear(protectedDataAvailable: true)
        XCTAssertEqual(try Data(contentsOf: files.source), outside)
        try manager.removeItem(at: files.directory)
        try manager.createSymbolicLink(at: files.directory, withDestinationURL: files.root)
        await expect(.unreadable) { _ = try await store.restore(protectedDataAvailable: true) }
        await expect(.deleteFailed) { try await store.clear(protectedDataAvailable: true) }
        XCTAssertEqual(try Data(contentsOf: files.source), outside)
    }

    func testDeletePermissionFailureThenRetry() async throws {
        let files = isolatedFiles()
        let working = LocalPortraitStorage(directory: files.directory)
        try await working.save(fixture(alpha: true), protectedDataAvailable: true)
        let failing = LocalPortraitStorage(directory: files.directory) {
            if $0 == .delete { throw POSIXError(.EACCES) }
        }
        await expect(.deleteFailed) { try await failing.clear(protectedDataAvailable: true) }
        XCTAssertTrue(FileManager.default.fileExists(atPath: files.record.path))
        try await working.clear(protectedDataAvailable: true)
        let recovered = try await working.restore(protectedDataAvailable: true)
        XCTAssertNil(recovered)
    }

    func testProtectedDataUnavailableDiffersFromCorruptAndDoesNotDelete() async throws {
        let files = isolatedFiles()
        let store = LocalPortraitStorage(directory: files.directory)
        let image = try fixture(alpha: true)
        try await store.save(image, protectedDataAvailable: true)
        let original = try Data(contentsOf: files.record)
        await expect(.protectedDataUnavailable) { _ = try await store.restore(protectedDataAvailable: false) }
        await expect(.protectedDataUnavailable) { try await store.save(image, protectedDataAvailable: false) }
        await expect(.protectedDataUnavailable) { try await store.clear(protectedDataAvailable: false) }
        XCTAssertEqual(try Data(contentsOf: files.record), original)
        _ = try await restore(store)
        try Data([7]).write(to: files.record)
        await expect(.invalid) { _ = try await store.restore(protectedDataAvailable: true) }
    }

    func testCancelledStagedSaveCannotCommitAcrossClear() async throws {
        let files = isolatedFiles()
        let staged = expectation(description: "A complete PNG is staged before the rename")
        let resume = DispatchSemaphore(value: 0)
        let store = LocalPortraitStorage(directory: files.directory) {
            if $0 == .commit {
                staged.fulfill()
                guard resume.wait(timeout: .now() + 10) == .success else { throw POSIXError(.ETIMEDOUT) }
            }
        }
        let baseline = LocalPortraitStorage(directory: files.directory)
        try await baseline.save(fixture(alpha: true), protectedDataAvailable: true)
        let old = try Data(contentsOf: files.record)
        let replacement = try fixture(alpha: false)
        let save = Task { try await store.save(replacement, protectedDataAvailable: true) }
        await fulfillment(of: [staged], timeout: 10)
        XCTAssertTrue(FileManager.default.fileExists(atPath: files.stage.path))
        XCTAssertEqual(try Data(contentsOf: files.record), old)
        save.cancel()
        let clear = Task { try await store.clear(protectedDataAvailable: true) }
        resume.signal()
        do {
            try await save.value
            XCTFail("Retired save committed")
        } catch is CancellationError {}
        try await clear.value
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: files.directory.path), [])
        let recovered = try await baseline.restore(protectedDataAvailable: true)
        XCTAssertNil(recovered)
    }

    func testLateRestoreCannotReplaceOpenPickerOrItsNewSelection() throws {
        var state = LocalPortraitSelection<String>()
        let selection = try XCTUnwrap(state.beginSelection())
        XCTAssertFalse(state.restore("saved"))
        XCTAssertTrue(state.startReading(selection))
        XCTAssertFalse(state.restore("saved"))
        state.finish(selection, with: .success("new"))
        XCTAssertFalse(state.restore("saved"))
        XCTAssertEqual(state.portrait, "new")
    }

    func testRestoreRetainsFailedPickerStatusAndRejectsBackgroundCallback() throws {
        var state = LocalPortraitSelection<String>()
        let selection = try XCTUnwrap(state.beginSelection())
        state.setForeground(false)
        XCTAssertFalse(state.restore("stale"))
        state.setForeground(true)
        let bad = try XCTUnwrap(state.beginSelection())
        state.finish(selection, with: .success("retired"))
        state.finish(bad, with: .failure(.tooLarge))
        XCTAssertTrue(state.restore("saved"))
        XCTAssertFalse(state.restore("second read"))
        XCTAssertEqual(state.portrait, "saved")
        XCTAssertEqual(state.failure, .tooLarge)
    }

    private func isolatedFiles() -> Files {
        let files = Files()
        addTeardownBlock { try? FileManager.default.removeItem(at: files.root) }
        return files
    }

    private func restore(_ store: LocalPortraitStorage) async throws -> CGImage {
        let image = try await store.restore(protectedDataAvailable: true)
        return try XCTUnwrap(image)
    }

    private func verifyFailedReplacement(at operation: LocalPortraitStorage.Operation, errno: POSIXErrorCode) async throws {
        let files = isolatedFiles()
        let store = LocalPortraitStorage(directory: files.directory)
        try await store.save(fixture(alpha: true), protectedDataAvailable: true)
        let old = try Data(contentsOf: files.record)
        let failing = LocalPortraitStorage(directory: files.directory) {
            if $0 == operation { throw POSIXError(errno) }
        }
        let replacement = try fixture(alpha: false)
        await expect(.writeFailed) { try await failing.save(replacement, protectedDataAvailable: true) }
        XCTAssertEqual(try Data(contentsOf: files.record), old)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: files.directory.path), ["portrait.png"])
    }

    private func expect(_ expected: LocalPortraitStorage.Failure,
                        file: StaticString = #filePath, line: UInt = #line,
                        _ operation: () async throws -> Void) async {
        do {
            try await operation()
            XCTFail("Expected \(expected)", file: file, line: line)
        } catch {
            XCTAssertEqual(error as? LocalPortraitStorage.Failure, expected, file: file, line: line)
        }
    }

    private func fixture(alpha: Bool, width: Int = 96) throws -> CGImage {
        let context = try XCTUnwrap(CGContext(data: nil, width: width, height: 48,
                                              bitsPerComponent: 8, bytesPerRow: 0,
                                              space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        context.setFillColor(red: 1, green: 0, blue: 1, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: width / 2, height: 48))
        if !alpha {
            context.setFillColor(red: 0, green: 1, blue: 0, alpha: 1)
            context.fill(CGRect(x: width / 2, y: 0, width: width - width / 2, height: 48))
        }
        return try XCTUnwrap(context.makeImage())
    }

    private func jpeg() throws -> Data {
        try encode(fixture(alpha: false), type: .jpeg, properties: [
            kCGImagePropertyOrientation: 6,
            kCGImagePropertyGPSDictionary: [kCGImagePropertyGPSLatitude: 20, kCGImagePropertyGPSLatitudeRef: "N"],
            kCGImagePropertyExifDictionary: [kCGImagePropertyExifUserComment: "private fixture"]
        ])
    }

    private func encode(_ image: CGImage, type: UTType, properties: [CFString: Any] = [:]) throws -> Data {
        let data = NSMutableData()
        let destination = try XCTUnwrap(CGImageDestinationCreateWithData(data, type.identifier as CFString, 1, nil))
        CGImageDestinationAddImage(destination, image, properties as CFDictionary)
        XCTAssertTrue(CGImageDestinationFinalize(destination))
        return data as Data
    }

    private func rgba(_ image: CGImage) -> [UInt8] {
        let context = CGContext(data: nil, width: image.width, height: image.height,
                                bitsPerComponent: 8, bytesPerRow: image.width * 4,
                                space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let bytes = context.data!.assumingMemoryBound(to: UInt8.self)
        return Array(UnsafeBufferPointer(start: bytes, count: context.bytesPerRow * image.height))
    }
}
