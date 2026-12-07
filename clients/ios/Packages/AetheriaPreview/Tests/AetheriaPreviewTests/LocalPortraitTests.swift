import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest
@testable import AetheriaPreview

final class LocalPortraitTests: XCTestCase {
    private let loader = LocalPortraitLoader()

    func testTransparentPNGKeepsPixelsAndAspect() async throws {
        let image = try await load(fixture(.png, width: 90, height: 30))
        XCTAssertEqual(image.width, 90)
        XCTAssertEqual(image.height, 30)
        var rgba = [UInt8](repeating: 0, count: 90 * 30 * 4)
        rgba.withUnsafeMutableBytes { buffer in
            let context = CGContext(data: buffer.baseAddress, width: 90, height: 30,
                                    bitsPerComponent: 8, bytesPerRow: 90 * 4,
                                    space: CGColorSpaceCreateDeviceRGB(),
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            context.draw(image, in: CGRect(x: 0, y: 0, width: 90, height: 30))
        }
        XCTAssertGreaterThan(rgba[0], 240)
        XCTAssertEqual(rgba[3], 255)
        XCTAssertEqual(rgba[89 * 4 + 3], 0)
    }

    func testJPEGOrientationAndTypeDetectedFromContent() async throws {
        let image = try await load(fixture(.jpeg, width: 120, height: 60, orientation: 6))
        XCTAssertEqual(image.width, 60)
        XCTAssertEqual(image.height, 120)
    }

    func testReadsBoundedRepresentationBeforeTemporaryURLExpires() async throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        try fixture(.jpeg, width: 120, height: 60, orientation: 6).write(to: url)
        let bytes = try LocalPortraitLoader.readFileRepresentation(url)
        try FileManager.default.removeItem(at: url)
        let image = try await loader.load(bytes: bytes)
        XCTAssertEqual(image.width, 60)
        XCTAssertEqual(image.height, 120)

        try Data(count: LocalPortraitLoader.byteLimit + 1).write(to: url)
        XCTAssertThrowsError(try LocalPortraitLoader.readFileRepresentation(url)) {
            XCTAssertEqual($0 as? LocalPortraitLoader.Failure, .tooLarge)
        }
    }

    func testDisplayDownsamplesWithoutCropping() async throws {
        let image = try await load(fixture(.png, width: 4096, height: 1024))
        XCTAssertEqual(image.width, 2048)
        XCTAssertEqual(image.height, 512)
    }

    func testRejectsCorruptionAndTruncation() async throws {
        let png = try fixture(.png)
        var corrupt = png
        corrupt[corrupt.count - 13] ^= 1
        try await reject(corrupt, because: .invalid)
        try await reject(Data(png.dropLast(8)), because: .invalid)

        let jpeg = try fixture(.jpeg)
        try await reject(Data(jpeg.dropLast(3)), because: .invalid)
        try await reject(jpeg + jpeg, because: .invalid)
    }

    func testRejectsWrongContentEvenWithPNGName() async throws {
        try await reject(Data("<html><script></script></html>".utf8), because: .unsupported)
        try await reject(fixture(.gif), because: .unsupported)
    }

    func testRejectsAnimatedPNG() async throws {
        // APNG animation control (2 frames, unlimited playback), including CRC.
        let control = Data([0, 0, 0, 8, 97, 99, 84, 76, 0, 0, 0, 2, 0, 0, 0, 0, 243, 141, 147, 112])
        var png = try fixture(.png)
        png.insert(contentsOf: control, at: 33)
        try await reject(png, because: .unsupported)
    }

    func testRejectsOversizedSourceEdgesAndFile() async throws {
        try await reject(fixture(.png, width: 4097, height: 1), because: .tooLarge)
        try await reject(fixture(.png, width: 1, height: 4097), because: .tooLarge)
        try await reject(Data(count: LocalPortraitLoader.byteLimit + 1), because: .tooLarge)
    }

    func testRejectsRemoteURLAndDirectory() async throws {
        do {
            _ = try await loader.load(URL(string: "https://example.invalid/portrait.png")!)
            XCTFail("Accepted remote URL")
        } catch let failure as LocalPortraitLoader.Failure {
            XCTAssertEqual(failure, .unsupported)
        }
        do {
            _ = try await loader.load(FileManager.default.temporaryDirectory)
            XCTFail("Accepted directory")
        } catch let failure as LocalPortraitLoader.Failure {
            XCTAssertEqual(failure, .unreadable)
        }
    }

    func testCancelledTaskCannotDecode() async throws {
        let task = Task {
            withUnsafeCurrentTask { $0?.cancel() }
            return try await load(fixture(.png))
        }
        do {
            _ = try await task.value
            XCTFail("Cancelled task decoded")
        } catch is CancellationError {}
    }

    func testReplacementFailureAndPickerCancellationKeepLastPortrait() throws {
        var state = LocalPortraitSelection<String>()
        let first = try XCTUnwrap(state.beginSelection())
        XCTAssertTrue(state.startReading(first))
        state.finish(first, with: .success("first"))
        let invalid = try XCTUnwrap(state.beginSelection())
        state.finish(invalid, with: .failure(.invalid))
        XCTAssertEqual(state.portrait, "first")
        XCTAssertEqual(state.failure, .invalid)
        let cancelled = try XCTUnwrap(state.beginSelection())
        state.cancel(cancelled)
        state.finish(cancelled, with: .success("late"))
        XCTAssertEqual(state.portrait, "first")
        XCTAssertNil(state.failure)
    }

    func testNewSelectionRetiresAnOlderSuccessAndFailure() throws {
        var state = LocalPortraitSelection<Int>()
        let a = try XCTUnwrap(state.beginSelection())
        XCTAssertTrue(state.startReading(a))
        let b = try XCTUnwrap(state.beginSelection())
        XCTAssertFalse(state.startReading(a))
        XCTAssertTrue(state.startReading(b))
        state.finish(a, with: .success(1))
        XCTAssertTrue(state.isLoading)
        state.finish(b, with: .success(2))
        state.finish(a, with: .failure(.invalid))
        XCTAssertEqual(state.portrait, 2)
        XCTAssertNil(state.failure)
        XCTAssertFalse(state.isLoading)
    }

    func testClearInvalidatesInFlightWorkAndUnreturnedPicker() throws {
        var state = LocalPortraitSelection<Int>()
        let committed = try XCTUnwrap(state.beginSelection())
        state.finish(committed, with: .success(1))
        for inFlight in [true, false] {
            let pending = try XCTUnwrap(state.beginSelection())
            if inFlight { XCTAssertTrue(state.startReading(pending)) }
            state.clear()
            XCTAssertFalse(state.startReading(pending))
            state.finish(pending, with: .success(2))
            state.finish(pending, with: .failure(.unreadable))
            XCTAssertNil(state.portrait)
            XCTAssertNil(state.failure)
            XCTAssertFalse(state.isLoading)
        }
    }

    func testBackgroundDiscardsPendingWorkAndResumesCommittedImage() throws {
        var state = LocalPortraitSelection<Int>()
        let first = try XCTUnwrap(state.beginSelection())
        state.finish(first, with: .success(1))
        let second = try XCTUnwrap(state.beginSelection())
        XCTAssertTrue(state.startReading(second))
        state.setForeground(false)
        XCTAssertNil(state.beginSelection())
        XCTAssertFalse(state.isLoading)
        state.setForeground(true)
        state.finish(second, with: .success(2))
        XCTAssertEqual(state.portrait, 1)
        XCTAssertNotNil(state.beginSelection())
    }

    private func load(_ data: Data) async throws -> CGImage {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: directory) }
        let url = directory.appendingPathComponent("portrait.png")
        try data.write(to: url)
        return try await loader.load(url)
    }

    private func reject(_ data: Data, because expected: LocalPortraitLoader.Failure,
                        file: StaticString = #filePath, line: UInt = #line) async throws {
        do {
            _ = try await load(data)
            XCTFail("Accepted invalid input", file: file, line: line)
        } catch let failure as LocalPortraitLoader.Failure {
            XCTAssertEqual(failure, expected, file: file, line: line)
        }
    }

    private func fixture(_ type: UTType, width: Int = 32, height: Int = 16,
                         orientation: Int = 1) throws -> Data {
        let context = try XCTUnwrap(CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                                              bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue))
        context.setFillColor(red: 1, green: 0, blue: 0, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: width / 2, height: height))
        let image = try XCTUnwrap(context.makeImage())
        let data = NSMutableData()
        let destination = try XCTUnwrap(CGImageDestinationCreateWithData(data, type.identifier as CFString, 1, nil))
        CGImageDestinationAddImage(destination, image, [kCGImagePropertyOrientation: orientation] as CFDictionary)
        XCTAssertTrue(CGImageDestinationFinalize(destination))
        return data as Data
    }
}
