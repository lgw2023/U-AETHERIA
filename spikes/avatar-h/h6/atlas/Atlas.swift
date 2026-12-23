import Foundation
import Metal

// Internal H6C vocabulary. The v1 manifest and the live emotion enum stay frozen.
enum MouthSlot: String, CaseIterable {
    case closed, parted, A, I, U, E, O, E03, E08
}

enum PlateRole: Hashable {
    case eye(Int, Bool), brow(Int, Bool), mouth(MouthSlot), blush

    var extent: (Int,Int) {
        switch self {
        case .eye: return (124,60)
        case .brow: return (96,16)
        case .mouth: return (96,36)
        case .blush: return (280,54)
        }
    }

    static let order: [PlateRole] = {
        let sides = (1...12).flatMap { id in [true,false].map { (id,$0) } }
        return sides.map { .eye($0.0,$0.1) } + sides.map { .brow($0.0,$0.1) }
            + MouthSlot.allCases.map { .mouth($0) } + [.blush]
    }()
}

struct Tile {
    let pixels: Pixels
    let origin: SIMD2<Int>
    init(_ source: Pixels, _ role: PlateRole) throws {
        try require((1...512).contains(source.w) && (1...512).contains(source.h)
                    && source.rgba.count == source.w*source.h*4,"invalid tile")
        let bounds = try source.bounds()
        let (width,height) = role.extent
        try require(bounds[2] <= width && bounds[3] <= height,"oversized ink")
        pixels = source.crop(bounds)
        origin = SIMD2(bounds[0],bounds[1])
    }

    // v1 data channels include baselines and opaque skin. Alpha cropping those
    // would change semantics. They remain registered, independently of v2 ink.
    init(registered: Pixels) {
        pixels = registered
        origin = .zero
    }
}

struct Sheet {
    struct Placement {
        let tile: Tile
        let x, y: Int
    }
    let entries: [Placement]
    let width, height: Int

    init(_ tiles: [Tile]) throws {
        var placements = [Placement]()
        var x = 0, y = 0, row = 0, right = 0
        for tile in tiles {
            let w = tile.pixels.w+4, h = tile.pixels.h+4
            if x+w > 512 { y += row; row = 0; x = 0 }
            try require(w <= 512 && y+h <= 512,"atlas page overflow")
            placements.append(Placement(tile:tile,x:x+2,y:y+2))
            x += w
            right = max(right,x)
            row = max(row,h)
        }
        try require(!placements.isEmpty,"empty page")
        entries = placements
        width = right
        height = y+row
    }

    func raster() -> Pixels {
        var page = Pixels(w:width,h:height,rgba:Array(repeating:0,count:width*height*4))
        for entry in entries {
            let p = entry.tile.pixels
            // Duplicate edge texels through the two-pixel gutter on all sides.
            for y in -2..<p.h+2 {
                for x in -2..<p.w+2 {
                    let src = 4*(max(0,min(p.h-1,y))*p.w+max(0,min(p.w-1,x)))
                    let dst = 4*((y+entry.y)*width+x+entry.x)
                    for c in 0..<4 { page.rgba[dst+c] = p.rgba[src+c] }
                }
            }
        }
        return page
    }
}

// Single owner, one replacement in flight. A cancelled upload remains charged
// until the fence completes and the retired resources have actually gone away.
struct Ledger {
    static let steady = 35*MiB/2, peak = 19*MiB
    private(set) var live = 0, high = 0
    private var flight: (old:Int, new:Int, staging:Int)?
    private var retiring = 0

    mutating func add(_ bytes: Int) throws {
        try require(flight == nil && retiring == 0 && bytes > 0 && bytes <= Self.steady-live,"steady cap")
        live += bytes
        high = max(high,live)
    }
    mutating func begin(old: Int, new: Int, staging: Int) throws {
        try require(flight == nil && retiring == 0 && old > 0 && old <= live
            && new > 0 && new <= Self.steady-(live-old) && staging >= 0
            && staging <= Self.peak-live && new <= Self.peak-live-staging,"switch cap")
        flight = (old,new,staging)
        high = max(high,live+new+staging)
    }
    mutating func completed(cancel: Bool) throws {
        guard let f = flight else { throw Failure("missing upload") }
        if !cancel { live = live-f.old+f.new }
        retiring = (cancel ? f.new : f.old)+f.staging
        flight = nil
    }
    mutating func reclaimed() throws {
        try require(flight == nil && retiring > 0,"missing fence")
        retiring = 0
    }
}
