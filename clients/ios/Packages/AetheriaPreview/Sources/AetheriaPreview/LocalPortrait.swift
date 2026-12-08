import CoreGraphics
import Darwin
import Foundation
import ImageIO
import OSLog
import UniformTypeIdentifiers
import zlib

/// Serializes access and decoding off the main actor. Cancellation also applies
/// to callers waiting for a previous ImageIO operation to finish.
public actor LocalPortraitLoader {
    public static let byteLimit = 16 * 1024 * 1024
    public static let sourceEdgeLimit = 4096
    public static let displayEdgeLimit = 2048

    public enum Failure: Error, Equatable {
        case unreadable, unsupported, invalid, tooLarge
    }

    private static let log = Logger(subsystem: "AetheriaPreview", category: "LocalPortrait")

    public init() {}

    public func load(_ url: URL) async throws -> CGImage {
        try Task.checkCancellation()
        guard url.isFileURL else { throw Failure.unsupported }
        let bytes = try await readSelection(url)
        return try load(bytes: bytes)
    }

    public func load(bytes: Data) throws -> CGImage {
        try Task.checkCancellation()
        guard bytes.count <= Self.byteLimit else { throw Failure.tooLarge }
        return try Self.decode(bytes)
    }

    /// Call synchronously inside the Photos provider's file representation callback.
    public static func readFileRepresentation(_ url: URL) throws -> Data {
        guard url.isFileURL else { throw Failure.unsupported }
        return try read(url)
    }

    private func readSelection(_ url: URL) async throws -> Data {
        guard url.startAccessingSecurityScopedResource() else {
            // Non-scoped URLs may already be readable inside the app sandbox.
            return try Self.read(url)
        }
        defer { url.stopAccessingSecurityScopedResource() }

        let coordinator = NSFileCoordinator(filePresenter: nil)
        return try await withTaskCancellationHandler {
            try Task.checkCancellation()
            let resources = try url.resourceValues(forKeys: [.isUbiquitousItemKey, .ubiquitousItemDownloadingStatusKey])
            if resources.isUbiquitousItem == true,
               resources.ubiquitousItemDownloadingStatus == .notDownloaded {
                throw Failure.unreadable
            }
            var failure: NSError?
            var result: Result<Data, Error>?
            coordinator.coordinate(readingItemAt: url, options: .withoutChanges, error: &failure) { selectedURL in
                result = Result { try Self.read(selectedURL) }
            }
            try Task.checkCancellation()
            guard failure == nil, let result else { throw Failure.unreadable }
            return try result.get()
        } onCancel: {
            coordinator.cancel()
        }
    }

    private static func read(_ url: URL) throws -> Data {
        let fd = url.withUnsafeFileSystemRepresentation { path in
            path.map { open($0, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW) } ?? -1
        }
        guard fd >= 0 else { throw Failure.unreadable }
        return try read(descriptor: fd)
    }

    static func read(descriptor fd: Int32) throws -> Data {
        let file = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        defer { try? file.close() }

        var info = stat()
        guard fstat(fd, &info) == 0, info.st_mode & S_IFMT == S_IFREG else {
            throw Failure.unreadable
        }
        guard info.st_size <= byteLimit else { throw Failure.tooLarge }

        var bytes = Data()
        // Read a sentinel byte to detect growth without trusting st_size.
        while bytes.count <= byteLimit {
            try Task.checkCancellation()
            let count = min(64 * 1024, byteLimit + 1 - bytes.count)
            guard let chunk = try file.read(upToCount: count), !chunk.isEmpty else { return bytes }
            bytes.append(chunk)
        }
        throw Failure.tooLarge
    }

    static func decode(_ bytes: Data, savedPNG: Bool = false) throws -> CGImage {
        let type: UTType
        if bytes.starts(with: [137, 80, 78, 71, 13, 10, 26, 10]) {
            type = .png
            try bytes.withUnsafeBytes { try validatePNG($0) }
        } else if !savedPNG, bytes.starts(with: [0xff, 0xd8]) {
            type = .jpeg
            try bytes.withUnsafeBytes { try validateJPEG($0) }
        } else {
            throw Failure.unsupported
        }

        try Task.checkCancellation()
        let options = [kCGImageSourceShouldCache: false] as CFDictionary
        guard let source = CGImageSourceCreateWithData(bytes as CFData, options),
              CGImageSourceGetType(source) as String? == type.identifier,
              CGImageSourceGetCount(source) == 1,
              CGImageSourceGetStatus(source) == .statusComplete,
              CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete,
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, options) as? [CFString: Any],
              let width = properties[kCGImagePropertyPixelWidth] as? Int,
              let height = properties[kCGImagePropertyPixelHeight] as? Int,
              width > 0, height > 0 else {
            throw Failure.invalid
        }
        // The per-edge limits also cap the total at 16,777,216 pixels.
        let edgeLimit = savedPNG ? displayEdgeLimit : sourceEdgeLimit
        guard max(width, height) <= edgeLimit else { throw Failure.tooLarge }

        try Task.checkCancellation()
        log.notice("Decode started")
        let thumbnailOptions: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: displayEdgeLimit,
            kCGImageSourceShouldCacheImmediately: true
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, thumbnailOptions as CFDictionary),
              CGImageSourceGetStatusAtIndex(source, 0) == .statusComplete,
              max(image.width, image.height) <= displayEdgeLimit else { throw Failure.invalid }
        try Task.checkCancellation()
        log.notice("Decode finished")
        return image
    }

    // ImageIO can display partial input. Check PNG framing and CRCs first,
    // including chunk CRCs beyond the part needed to render a thumbnail.
    private static func validatePNG(_ bytes: UnsafeRawBufferPointer) throws {
        var offset = 8
        while bytes.count - offset >= 12 {
            try Task.checkCancellation()
            let length = Int(bigEndian32(bytes, at: offset))
            guard length <= bytes.count - offset - 12 else { throw Failure.invalid }
            let type = bigEndian32(bytes, at: offset + 4)
            if type == 0x6163544c || type == 0x6663544c || type == 0x66644154 {
                throw Failure.unsupported // acTL, fcTL, fdAT
            }
            let checksumOffset = offset + 8 + length
            let payload = bytes.baseAddress!.advanced(by: offset + 4).assumingMemoryBound(to: UInt8.self)
            guard crc32(0, payload, UInt32(4 + length)) == bigEndian32(bytes, at: checksumOffset) else {
                throw Failure.invalid
            }
            offset = checksumOffset + 4
            if type == 0x49454e44 { // IEND
                guard length == 0, offset == bytes.count else { throw Failure.invalid }
                return
            }
        }
        throw Failure.invalid
    }

    private static func bigEndian32(_ bytes: UnsafeRawBufferPointer, at offset: Int) -> UInt32 {
        UInt32(bigEndian: bytes.loadUnaligned(fromByteOffset: offset, as: UInt32.self))
    }

    // Walk JPEG segments and entropy scans to find the real end marker, not
    // an EOI in an EXIF thumbnail. Extra streams (including MPO) are rejected.
    private static func validateJPEG(_ bytes: UnsafeRawBufferPointer) throws {
        var offset = 2
        var inScan = false
        var sawScan = false
        while offset < bytes.count {
            try Task.checkCancellation()
            if inScan {
                while offset < bytes.count, bytes[offset] != 0xff {
                    offset += 1
                    if offset.isMultiple(of: 65536) { try Task.checkCancellation() }
                }
            }
            guard offset < bytes.count, bytes[offset] == 0xff else { throw Failure.invalid }
            repeat { offset += 1 } while offset < bytes.count && bytes[offset] == 0xff
            guard offset < bytes.count else { throw Failure.invalid }
            let marker = bytes[offset]
            offset += 1
            if inScan && (marker == 0 || (0xd0...0xd7).contains(marker)) { continue }
            if marker == 0xd9 {
                guard sawScan, offset == bytes.count else { throw Failure.invalid }
                return
            }
            guard marker >= 0xc0, !(0xd0...0xd8).contains(marker),
                  bytes.count - offset >= 2 else { throw Failure.invalid }
            let length = Int(bytes[offset]) * 256 + Int(bytes[offset + 1])
            guard length >= 2, length <= bytes.count - offset else { throw Failure.invalid }
            inScan = marker == 0xda
            sawScan = sawScan || inScan
            offset += length
        }
        throw Failure.invalid
    }
}

/// Keeps a committed portrait while rejecting stale picker, decode and failure
/// results. An invalidation retires both pending and in-flight selections.
public struct LocalPortraitSelection<Portrait> {
    public private(set) var portrait: Portrait?
    public private(set) var isLoading = false
    public private(set) var failure: LocalPortraitLoader.Failure?
    private var selection: UUID?
    private var isForeground = true

    public init() {}

    public var isSelecting: Bool { selection != nil }

    /// A cold read can fill an empty selection, but must never replace a
    /// newer preview or a picker that is still open.
    @discardableResult
    public mutating func restore(_ portrait: Portrait) -> Bool {
        guard isForeground, selection == nil, self.portrait == nil else { return false }
        self.portrait = portrait
        return true
    }

    public mutating func beginSelection() -> UUID? {
        guard isForeground else { return nil }
        invalidate()
        let id = UUID()
        selection = id
        return id
    }

    public mutating func startReading(_ id: UUID) -> Bool {
        guard selection == id, !isLoading else { return false }
        isLoading = true
        return true
    }

    public func isReading(_ id: UUID) -> Bool {
        selection == id && isLoading
    }

    public mutating func finish(_ id: UUID, with result: Result<Portrait, LocalPortraitLoader.Failure>) {
        guard selection == id else { return }
        invalidate()
        switch result {
        case .success(let portrait): self.portrait = portrait
        case .failure(let failure): self.failure = failure
        }
    }

    public mutating func cancel(_ id: UUID) {
        guard selection == id else { return }
        invalidate()
    }

    public mutating func clear() {
        invalidate()
        portrait = nil
    }

    public mutating func setForeground(_ foreground: Bool) {
        isForeground = foreground
        if !foreground { invalidate() }
    }

    private mutating func invalidate() {
        selection = nil
        isLoading = false
        failure = nil
    }
}
