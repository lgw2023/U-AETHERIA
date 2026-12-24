import Foundation
import CryptoKit

let MiB = 1 << 20
func digest(_ data: Data) -> String {
    SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
}

func snapshot(_ file: URL, _ cap: Int) throws -> Data {
    let fd = open(file.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
    guard fd >= 0 else { throw Failure("cannot open \(file.lastPathComponent)") }
    let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    defer { try? handle.close() }
    var info = stat()
    try require(fstat(fd, &info) == 0 && info.st_mode & S_IFMT == S_IFREG &&
                info.st_size > 0 && info.st_size <= cap, "invalid file type or size")
    #if NATIVE_LIBRARIES
    // A file-backed mapping of a mutable sibling would invalidate verification.
    // Use a private copy whose pages are returned on release, even if the
    // allocator caches large FileHandle buffers under memory pressure.
    let size = Int(info.st_size)
    if size >= 256 * 1024 {
        guard let address = mmap(nil, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0),
              address != MAP_FAILED else { throw Failure("snapshot allocation") }
        var offset = 0, extra: UInt8 = 0
        while offset < size {
            let n = read(fd, address.advanced(by: offset), size - offset)
            if n < 0 && errno == EINTR { continue }
            guard n > 0 else { munmap(address, size); throw Failure("short snapshot") }
            offset += n
        }
        var n: Int
        repeat { n = read(fd, &extra, 1) } while n < 0 && errno == EINTR
        guard n == 0 else { munmap(address, size); throw Failure("snapshot length") }
        return Data(bytesNoCopy: address, count: size, deallocator: .unmap)
    }
    #endif
    let bytes = try handle.read(upToCount: cap+1) ?? Data()
    try require(bytes.count == info.st_size, "snapshot length")
    return bytes
}

struct Pixels {
    let w, h: Int
    var rgba: [UInt8]

    init(w: Int, h: Int, rgba: [UInt8]) {
        self.w = w
        self.h = h
        self.rgba = rgba
    }

    init(_ data: Data, width: Int, height: Int) throws {
        try require((1...4096).contains(width) && (1...5462).contains(height), "dimensions")
        try require(data.count >= 45 && data.prefix(8) == Data([137,80,78,71,13,10,26,10])
                    && data[24] == 8 && data[25] == 6 && data[28] == 0, "expected RGBA8 PNG")
        var cursor = 8
        while cursor < data.count {
            try require(data.count-cursor >= 12, "short PNG chunk")
            let size = data[cursor..<cursor+4].reduce(0) { $0*256+Int($1) }
            let kind = String(decoding: data[cursor+4..<cursor+8], as: UTF8.self)
            cursor += size+12
            try require(cursor <= data.count && ["IHDR","sRGB","IDAT","IEND"].contains(kind)
                        && (kind != "IEND" || (size == 0 && cursor == data.count)), "invalid PNG chunk")
        }
        try require(data.suffix(8).prefix(4) == Data("IEND".utf8), "missing PNG end")
        var bytes = [UInt8](repeating: 0, count: width*height*4)
        let ok = data.withUnsafeBytes { readRGBA($0.baseAddress, $0.count, Int32(width), Int32(height), &bytes) }
        try require(ok == 1, "PNG decode or extent mismatch")
        self.init(w: width, h: height, rgba: bytes)
    }

    func encode() throws -> Data {
        var n = 0
        try require(writeRGBA(rgba, Int32(w), Int32(h), nil, &n) == 1, "PNG size")
        var data = Data(count: n)
        let ok = data.withUnsafeMutableBytes { writeRGBA(rgba, Int32(w), Int32(h), $0.baseAddress, &n) }
        try require(ok == 1, "PNG encode")
        return data.prefix(n)
    }

    func bounds() throws -> [Int] {
        var x0 = w, x1 = -1, y0 = h, y1 = -1
        for i in 0..<w*h where rgba[i*4+3] != 0 {
            x0 = min(x0,i%w)
            x1 = max(x1,i%w)
            y0 = min(y0,i/w)
            y1 = max(y1,i/w)
        }
        try require(x1 >= x0, "empty material")
        return [x0,y0,x1-x0+1,y1-y0+1]
    }

    func crop(_ r: [Int]) -> Pixels {
        var data = [UInt8]()
        for y in r[1]..<r[1]+r[3] {
            let start = (y*w+r[0])*4
            data += rgba[start..<start+r[2]*4]
        }
        return Pixels(w: r[2], h: r[3], rgba: data)
    }
}
