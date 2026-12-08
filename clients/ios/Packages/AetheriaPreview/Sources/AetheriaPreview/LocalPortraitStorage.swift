import CoreGraphics
import Darwin
import Foundation
import ImageIO
import OSLog
import UniformTypeIdentifiers

/// One PNG in Application Support. The staged file never participates in recovery.
public actor LocalPortraitStorage {
    public enum Failure: Error, Equatable {
        case protectedDataUnavailable, unreadable, invalid, tooLarge, writeFailed, deleteFailed
    }

    enum Operation { case read, write, commit, delete }

    private let directoryOverride: URL?
    private let before: @Sendable (Operation) throws -> Void
    private let log = Logger(subsystem: "AetheriaPreview", category: "LocalPortrait")

    public init() {
        directoryOverride = nil
        before = { _ in }
    }

    init(directory: URL, before: @escaping @Sendable (Operation) throws -> Void = { _ in }) {
        directoryOverride = directory
        self.before = before
    }

    private func directory() throws -> URL {
        if let directoryOverride { return directoryOverride }
        guard let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
        else { throw Failure.unreadable }
        return support.appendingPathComponent("LocalPortrait", isDirectory: true)
    }

    public func restore(protectedDataAvailable: Bool) throws -> CGImage? {
        try Task.checkCancellation()
        guard protectedDataAvailable else { throw Failure.protectedDataUnavailable }
        do {
            let directory = try directory()
            guard try directoryExists(directory) else { return nil }
            // A process may have ended after staging. A failed cleanup must not
            // prevent reading an independently valid committed image.
            try? remove(directory.appendingPathComponent("portrait.pending"))
            try before(.read)
            let url = directory.appendingPathComponent("portrait.png")
            let descriptor = url.withUnsafeFileSystemRepresentation {
                open($0!, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW)
            }
            if descriptor < 0 {
                if errno == ENOENT { return nil }
                throw Failure.unreadable
            }
            let bytes = try LocalPortraitLoader.read(descriptor: descriptor)
            return try LocalPortraitLoader.decode(bytes, savedPNG: true)
        } catch let error as CancellationError {
            throw error
        } catch LocalPortraitLoader.Failure.tooLarge {
            throw Failure.tooLarge
        } catch LocalPortraitLoader.Failure.unreadable {
            throw Failure.unreadable
        } catch is LocalPortraitLoader.Failure {
            throw Failure.invalid
        } catch let failure as Failure {
            throw failure
        } catch {
            throw Failure.unreadable
        }
    }

    public func save(_ image: CGImage, protectedDataAvailable: Bool) throws {
        try Task.checkCancellation()
        guard protectedDataAvailable else { throw Failure.protectedDataUnavailable }
        let bytes = try encode(image)
        try Task.checkCancellation()
        do {
            let directory = try directory()
            if try !directoryExists(directory) {
                try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            }
            try protect(directory)
            let stage = directory.appendingPathComponent("portrait.pending")
            let record = directory.appendingPathComponent("portrait.png")
            try remove(stage)
            defer { try? remove(stage) }
            try before(.write)
            #if os(iOS)
            try bytes.write(to: stage, options: [.withoutOverwriting, .completeFileProtection])
            #else
            try bytes.write(to: stage, options: .withoutOverwriting)
            #endif
            log.notice("Portrait stage written")
            try protect(stage)
            try before(.commit)
            try Task.checkCancellation()
            // Same directory and filesystem. This is the sole save commit point.
            let result = stage.withUnsafeFileSystemRepresentation { source in
                record.withUnsafeFileSystemRepresentation { rename(source!, $0!) }
            }
            guard result == 0 else { throw Failure.writeFailed }
            log.notice("Portrait save committed")
        } catch let error as CancellationError {
            throw error
        } catch {
            throw Failure.writeFailed
        }
    }

    public func clear(protectedDataAvailable: Bool) throws {
        guard protectedDataAvailable else { throw Failure.protectedDataUnavailable }
        do {
            let directory = try directory()
            guard try directoryExists(directory) else { return }
            try before(.delete)
            try remove(directory.appendingPathComponent("portrait.pending"))
            // No suspension since actor entry. Any earlier save has either
            // committed or stopped, and a cancelled enqueued save cannot commit.
            try remove(directory.appendingPathComponent("portrait.png"))
            log.notice("Portrait clear committed")
        } catch {
            throw Failure.deleteFailed
        }
    }

    private func directoryExists(_ url: URL) throws -> Bool {
        var info = stat()
        let result = url.withUnsafeFileSystemRepresentation { lstat($0!, &info) }
        if result != 0, errno == ENOENT { return false }
        guard result == 0, info.st_mode & S_IFMT == S_IFDIR else { throw Failure.unreadable }
        return true
    }

    private func remove(_ url: URL) throws {
        let result = url.withUnsafeFileSystemRepresentation { unlink($0!) }
        guard result == 0 || errno == ENOENT else { throw Failure.deleteFailed }
    }

    private func protect(_ url: URL) throws {
        #if os(iOS)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.complete],
                                              ofItemAtPath: url.path)
        #if !targetEnvironment(simulator)
        let protection = try FileManager.default.attributesOfItem(atPath: url.path)[.protectionKey]
        guard protection as? FileProtectionType == .complete || protection as? String == FileProtectionType.complete.rawValue
        else { throw Failure.writeFailed }
        #endif
        #endif
        var url = url
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try url.setResourceValues(values)
    }

    private func encode(_ image: CGImage) throws -> Data {
        guard max(image.width, image.height) <= LocalPortraitLoader.displayEdgeLimit else {
            throw Failure.tooLarge
        }
        // Copy only display pixels into an 8-bit sRGB surface. The encoder
        // receives no source properties, orientation tag, or auxiliary images.
        guard let context = CGContext(data: nil, width: image.width, height: image.height,
                                      bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { throw Failure.writeFailed }
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let bytes = NSMutableData()
        guard let pixels = context.makeImage(),
              let destination = CGImageDestinationCreateWithData(bytes, UTType.png.identifier as CFString, 1, nil)
        else { throw Failure.writeFailed }
        CGImageDestinationAddImage(destination, pixels, nil)
        guard CGImageDestinationFinalize(destination) else { throw Failure.writeFailed }
        return try displayPNG(bytes as Data)
    }

    private func displayPNG(_ bytes: Data) throws -> Data {
        // ImageIO may synthesize an EXIF chunk even from a fresh bitmap.
        // Keep only PNG chunks needed for pixels, alpha, and color management.
        let displayChunks: Set<UInt32> = [
            0x49484452, 0x49444154, 0x49454e44, // IHDR, IDAT, IEND
            0x504c5445, 0x74524e53,             // PLTE, tRNS
            0x73475242, 0x69434350, 0x67414d41, 0x6348524d // sRGB, iCCP, gAMA, cHRM
        ]
        var display = Data(bytes.prefix(8))
        try bytes.withUnsafeBytes { buffer in
            var offset = 8
            while buffer.count - offset >= 12 {
                try Task.checkCancellation()
                let length = Int(UInt32(bigEndian: buffer.loadUnaligned(fromByteOffset: offset, as: UInt32.self)))
                guard length <= buffer.count - offset - 12 else { throw Failure.writeFailed }
                let end = offset + length + 12
                let type = UInt32(bigEndian: buffer.loadUnaligned(fromByteOffset: offset + 4, as: UInt32.self))
                if displayChunks.contains(type) {
                    guard end - offset <= LocalPortraitLoader.byteLimit - display.count else { throw Failure.tooLarge }
                    display.append(contentsOf: buffer[offset..<end])
                }
                if type == 0x49454e44, end == buffer.count { return }
                offset = end
            }
            throw Failure.writeFailed
        }
        return display
    }
}
