import Foundation
import CoreGraphics
import ImageIO
import CommonCrypto
import Compression
import QuartzCore

enum ClipError: Error { case invalidIndex, invalidImage }

/// The host supplies a monotonic playhead. A paused frame has no running timer.
/// Decode on the caller's worker queue. Present only a current result on main.
struct Portrait: Decodable, Sendable {
    struct Frame: Decodable, Sendable {
        let file: String
        let tick: Int
        let hash: String
    }
    let width, height, rate: Int
    // Scanning the fixed-width records once is sufficient. Do not format
    // hundreds of unused filenames or allocate all the hash strings at launch.
    struct Frames: Decodable, RandomAccessCollection, Sendable {
        typealias Index = Int
        private let source: [Frame]?
        private let table: Data
        private let tick: Int
        init(from decoder: Decoder) throws {
            source = try [Frame](from: decoder)
            table = Data()
            tick = 0
        }
        init(table: Data, first: Int) {
            self.table = table
            source = nil
            tick = first
        }
        var startIndex: Int { 0 }
        var endIndex: Int { source?.count ?? ((table.count-36)/64) }
        subscript(_ i: Int) -> Frame {
            if let source { return source[i] }
            precondition(i >= 0 && i < endIndex)
            let offset = 36 + i*64
            let hash = table.withUnsafeBytes { (p: UnsafeRawBufferPointer) in
                String(decoding:p[offset..<(offset+64)],as: UTF8.self)
            }
            return Frame(file:"\(tick+i).png", tick:tick+i, hash:hash)
        }
    }
    let frames: Frames
    static func digest(_ data: Data) -> Data {
        precondition(data.count <= Int(UInt32.max))
        var out = [UInt8](repeating:0,count:Int(CC_SHA256_DIGEST_LENGTH))
        data.withUnsafeBytes { p in
            _ = CC_SHA256(p.baseAddress,CC_LONG(p.count),&out)
        }
        return Data(out)
    }
    let origin, alpha, color: String
    // Fixed-stride, validated index for Qiguang's 600x800 strip. Never
    // accept a sidecar made from a different manifest. JSON remains authoritative.
    static func compact(_ folder: URL, manifest: Data) -> Portrait? {
        let url = folder.appendingPathComponent("fast/index.v1")
        guard let bytes = try? Data(contentsOf: url), bytes.count >= 100,
              (bytes.count-36)%64 == 0,
              manifest.count <= Int(UInt32.max), bytes.prefix(32).elementsEqual(digest(manifest)) else { return nil }
        let first = Int(bytes[32..<36].reduce(UInt32(0)) { $0 << 8 | UInt32($1) })
        guard bytes.withUnsafeBytes({ (ptr: UnsafeRawBufferPointer) in
            for i in 36..<ptr.count {
                let b = ptr[i]
                if !(48...57).contains(b) && !(97...102).contains(b) { return false }
            }
            return true
        }) else { return nil }
        let frames = Frames(table:bytes,first:first)
        return Portrait(width:600,height:800,rate:60,frames:frames,origin:"topLeft",alpha:"straight",color:"sRGB")
    }
    func writeIndex(_ folder: URL) throws {
        let manifest = try Data(contentsOf:folder.appendingPathComponent("clip.json"))
        var bytes = Self.digest(manifest)
        withUnsafeBytes(of: UInt32(frames[0].tick).bigEndian) { bytes.append(contentsOf:$0) }
        for f in frames { bytes.append(contentsOf:f.hash.utf8) }
        try bytes.write(to:folder.appendingPathComponent("fast/index.v1"),options:.atomic)
    }
    static func load(_ folder: URL, accelerated: Bool = false) throws -> Portrait {
        let data = try Data(contentsOf: folder.appendingPathComponent("clip.json"))
        if accelerated, let indexed = compact(folder,manifest:data) { return indexed }
        let clip = try JSONDecoder().decode(Portrait.self, from: data)
        guard clip.width == 600, clip.height == 800, clip.rate == 60,
              clip.origin == "topLeft", clip.alpha == "straight", clip.color == "sRGB",
              !clip.frames.isEmpty,
              clip.frames.enumerated().allSatisfy({ index, frame in
                  frame.hash.count == 64 && frame.hash.allSatisfy({ $0.isHexDigit }) && frame.file == "\(frame.tick).png" && frame.tick == clip.frames[0].tick + index
              }) else { throw ClipError.invalidIndex }
        return clip
    }
    func index(at seconds: TimeInterval) -> Int {
        guard seconds.isFinite else { return 0 }
        return Int(min(Double(frames.count - 1), max(0, (seconds * Double(rate)).rounded(.down))))
    }
    func decode(_ folder: URL, at seconds: TimeInterval) throws -> CGImage {
        let url = folder.appendingPathComponent(frames[index(at: seconds)].file)
        let options = [kCGImageSourceShouldCacheImmediately: true] as CFDictionary
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, options),
              image.width == width, image.height == height,
              [.premultipliedFirst, .premultipliedLast, .first, .last].contains(image.alphaInfo)
        else { throw ClipError.invalidImage }
        return image
    }
    /// Optional content-addressed cache. Read only one independently
    /// compressed frame. Missing or damaged caches fall back to the master.
    // An optional, single mapped poster for the first demand of a new instance.
    // No PNG or LZ4 decode can occur in this synchronous path.
    func poster(_ dir:URL) -> CGImage? {
        let url = dir.appendingPathComponent("fast").appendingPathComponent(frames[0].hash+".rgba")
        guard let bytes = try? Data(contentsOf:url,options:.alwaysMapped),
              bytes.count == width*height*4 else { return nil }
        return makeImage(bytes)
    }
    func playbackImage(_ dir: URL, index i: Int) throws -> CGImage {
        let url = dir.appendingPathComponent("fast").appendingPathComponent(frames[i].hash+".lz4")
        let size=width*height*4
        if let compressed=try? Data(contentsOf:url,options:.mappedIfSafe),
           !compressed.isEmpty, compressed.count<=size+65536 {
            var rgba=Data(count:size+1)
            let count=rgba.withUnsafeMutableBytes { dst in
                compressed.withUnsafeBytes { src in
                    compression_decode_buffer(dst.bindMemory(to:UInt8.self).baseAddress!,dst.count,
                        src.bindMemory(to:UInt8.self).baseAddress!,src.count,nil,COMPRESSION_LZ4)
                }
            }
            if count == size, let frame = makeImage(rgba) { return frame }
        }
        return try decode(dir,at:(Double(i)+0.5)/Double(rate))
    }
    private func makeImage(_ rgba:Data) -> CGImage? {
        guard let provider = CGDataProvider(data:rgba as CFData) else { return nil }
        return CGImage(width:width,height:height,bitsPerComponent:8,bitsPerPixel:32,bytesPerRow:width*4,
            space:CGColorSpace(name:CGColorSpace.sRGB)!,bitmapInfo:CGBitmapInfo(rawValue:CGImageAlphaInfo.premultipliedLast.rawValue),
            provider:provider,decode:nil,shouldInterpolate:true,intent:.defaultIntent)
    }
    /// Bottom alignment hides the cropped belt edge. Keep the original aspect.
    func rect(in bounds: CGRect) -> CGRect {
        let scale = min(bounds.width / CGFloat(width), bounds.height / CGFloat(height))
        let w = scale * CGFloat(width), h = scale * CGFloat(height)
        return CGRect(x: bounds.midX - w / 2, y: bounds.maxY - h, width: w, height: h)
    }
    @MainActor func present(_ image: CGImage?, in layer: CALayer, bounds: CGRect, scale: CGFloat) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        layer.isOpaque = false
        layer.contentsScale = scale
        layer.contentsGravity = .resizeAspect
        layer.frame = rect(in: bounds)
        layer.contents = image
        CATransaction.commit()
    }
}
