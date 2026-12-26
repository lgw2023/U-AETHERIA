import CryptoKit
import Foundation

struct HoldMedia {
    let tiles: Data
    enum Load {
        case absent, installed(HoldMedia)
    }

    static func load(_ root: URL) throws -> Load {
        let files = ["H10.bin", "H10.bin.sig", "pin/6"].map { root.appendingPathComponent($0) }
        var missing = 0
        for file in files {
            var info = stat()
            if lstat(file.path, &info) != 0 {
                try require(errno == ENOENT, "H10 inventory")
                missing += 1
            }
        }
        if missing == files.count { return .absent }
        try require(missing == 0, "incomplete H10")
        let pub = try snapshot(files[2], 65)
        try require(pub.count == 65 && digest(pub) == holdPinDigest, "H10 issuer")
        let key = try P256.Signing.PublicKey(x963Representation: pub)
        let sig = try P256.Signing.ECDSASignature(derRepresentation: snapshot(files[1], 128))
        let data = try snapshot(files[0], 896*1024)
        try require(key.isValidSignature(sig, for: data), "H10 signature")
        return .installed(HoldMedia(tiles: try decode(data)))
    }

    private static func decode(_ data: Data) throws -> Data {
        try require(data.count >= 160 && data.prefix(8) == Data("UAH10v01".utf8), "H10 header")
        let binding = data[8..<40].map { String(format: "%02x", $0) }.joined()
        try require(binding == Seat.revision && data[132..<160].allSatisfy { $0 == 0 }, "H10 binding")
        func word(_ p: Int) -> Int { Int(data[p]) + 256*Int(data[p+1]) }
        let count = word(74), entries = word(76), start = 160+entries*2
        try require(word(72) == 4 && word(78) == 0 && (1...888).contains(count) &&
                    (1...3072).contains(entries) && data.count == start+count*1024, "H10 length")
        var meta = [SIMD4<Int32>]()
        var cursor = 0, used = 0
        for (j, limit) in [210,220,230,228].enumerated() {
            let r = (0..<4).map { word(80+j*8+$0*2) }
            try require(r.allSatisfy { $0%16 == 0 } && r[2] > 0 && r[3] > 0 &&
                        r[0]+r[2] <= 800 && r[1] >= 736 && r[1]+r[3] <= 2080, "H10 crop")
            meta.append(SIMD4(r.map(Int32.init)))
            var w = r[2], h = r[3], last: SIMD4<Int32>?
            var ids = Set<Int>()
            for _ in 0..<11 {
                if let last { meta.append(last); continue }
                let columns = (w+15)/16, end = cursor+columns*((h+15)/16)
                try require(end <= entries, "H10 map")
                let mip = SIMD4(Int32(cursor),Int32(w),Int32(h),Int32(columns))
                meta.append(mip)
                while cursor < end {
                    let id = word(160+cursor*2)
                    try require(id <= used+1 && id <= count, "H10 index")
                    if id > 0 { ids.insert(id) }
                    used = max(id,used)
                    cursor += 1
                }
                if w == 1 && h == 1 { last = mip }
                w = max(1,w/2)
                h = max(1,h/2)
            }
            try require(last != nil && (1...limit).contains(ids.count), "H10 layer")
        }
        try require(used == count && cursor == entries, "H10 trailing tiles")
        // Four 12-vector layers, five fixed-point landmarks, map at vector 53.
        let book = meta[12]
        for i in 0..<5 {
            let x = Int32(word(112+i*4)), y = Int32(word(114+i*4))
            try require(x >= book.x*16 && x < (book.x+book.z)*16 &&
                        y >= book.y*16 && y < (book.y+book.w)*16, "H10 landmark")
            meta.append(SIMD4(x,y,0,0))
        }
        var header = meta.withUnsafeBytes { Data($0) }
        header.append(data[160..<start])
        header.count = 8192
        guard let mapped = coldStorage([header, data[start...]], minimum: 1) else {
            throw Failure("H10 cold storage")
        }
        return mapped
    }
}
