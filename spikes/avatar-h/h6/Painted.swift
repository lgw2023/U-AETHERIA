import Foundation
import CryptoKit

// H6-private, digest-pinned overlay. The signed H01 remains independently
// mandatory. No paths, shaders, scripts or replacement skeleton in the overlay.
struct Painted: Codable {
    static let ids = [4,9,12,2,7,10,5,11,3,8]
    static let speech = ["closed","parted","A","I","U","E","O","E03","E08"]
    struct Entry: Codable {
        let key: String
        let page, u, v, x, y, w, h: Int
        var address: SIMD4<Int32> { SIMD4(Int32(u-x),Int32(v-y),Int32(x),Int32(y)) }
        var limit: SIMD4<Int32> { SIMD4(Int32(x+w),Int32(y+h),Int32(page),0) }
    }
    struct Page: Codable {
        let w, h: Int
        let bytes: Data
        var pixels: Pixels { Pixels(w:w,h:h,rgba:Array(bytes)) }
    }
    let format: String
    let base: String
    let slots: [String]
    let sources: [String:String]
    let pages: [Page]
    let entries: [Entry]

    static func groups() -> [[String]] {
        let eyes = ids.flatMap { ["r\($0)","l\($0)"] }
        let brows = ids.flatMap { ["R\($0)","L\($0)"] }
        let lips = ids.map { "m\($0)" } + speech.map { "s"+$0 }
        return [Array(eyes.prefix(12)),Array(eyes.dropFirst(12))+Array(brows.prefix(10)),
                Array(brows.dropFirst(10))+lips,["blush"]]
    }

    func validate(_ stage: Stage) throws {
        try require(sources["C2"] == "4ed89503da249c491417ce238ab21d0a6d2c48877192b7036ec217ad58beab3a",
                    "expected approved C2 redraw")
        try require(slots == Self.speech && format == "h-stage-v2" && base == stage.sourceDigest &&
                    Set(sources.keys) == Set(["A","B","C1","C2"]) &&
                    sources.values.allSatisfy { $0.count == 64 && $0.allSatisfy(\.isHexDigit) },"art identity")
        let groups = Self.groups()
        try require(pages.count == groups.count && entries.map(\.key) == groups.flatMap { $0 },"slot order")
        for (i,page) in pages.enumerated() {
            try require((5...512).contains(page.w) && (5...512).contains(page.h)
                        && page.bytes.count == page.w*page.h*4,"page extent")
            var occupied = [Bool](repeating:false,count:page.w*page.h)
            for e in entries where groups[i].contains(e.key) {
                try require(e.page == i && (1...508).contains(e.w) && (1...508).contains(e.h)
                            && (2...510).contains(e.u) && (2...510).contains(e.v)
                            && e.u+e.w+2 <= page.w && e.v+e.h+2 <= page.h,"atlas bounds")
                let bounds: [Int]
                switch e.key.first {
                case "r": bounds = [408,528,160,104]
                case "l": bounds = [611,525,160,104]
                case "R": bounds = [440,490,101,39]
                case "L": bounds = [627,490,101,39]
                case "b": bounds = [448,607,279,66]
                default: bounds = [530,677,115,55]
                }
                try require(stage.canvas.contains([e.x,e.y,e.w,e.h]) && e.x >= bounds[0] && e.y >= bounds[1]
                    && e.x+e.w <= bounds[0]+bounds[2] && e.y+e.h <= bounds[1]+bounds[3],"face bounds")
                var ink = false
                for y in -2..<e.h+2 {
                    for x in -2..<e.w+2 {
                        let j = (e.v+y)*page.w+e.u+x
                        guard !occupied[j] else { throw Failure("overlap") }
                        occupied[j] = true
                        if x < 0 || x >= e.w || y < 0 || y >= e.h {
                            let k = (e.v+max(0,min(e.h-1,y)))*page.w+e.u+max(0,min(e.w-1,x))
                            for c in 0..<4 where page.bytes[j*4+c] != page.bytes[k*4+c] {
                                throw Failure("broken gutter")
                            }
                        } else if page.bytes[j*4+3] != 0 { ink = true }
                    }
                }
                try require(ink,"slot population")
            }
        }
    }

    static let issuer = "631d92d3c63a5b87a9bfbeaa9dc37fb8bda2d64c3a1bd2a5b9d4ffcf49fd4d8d"

    static func load(_ path: String, _ pin: String, _ stage: Stage) throws -> Self {
        let file = URL(fileURLWithPath:path)
        let data = try snapshot(file,4*MiB)
        let pub = try snapshot(URL(fileURLWithPath:pin),65)
        try require(digest(pub) == issuer,"overlay issuer")
        let key = try P256.Signing.PublicKey(x963Representation:pub)
        let sig = try P256.Signing.ECDSASignature(derRepresentation:snapshot(file.appendingPathExtension("sig"),128))
        try require(key.isValidSignature(sig,for:data),"overlay signature")
        let art = try PropertyListDecoder().decode(Self.self,from:data)
        try art.validate(stage)
        return art
    }
}
