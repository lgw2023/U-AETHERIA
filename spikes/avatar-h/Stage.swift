import Foundation
import CryptoKit

struct Stage: Codable {
    struct Canvas: Codable {
        let width, height: Int
        let cropEdges: [String]
        let viewport: [Int]

        func contains(_ r: [Int]) -> Bool {
            r.count == 4 && (1...width).contains(r[2]) && (1...height).contains(r[3])
                && (0...width-r[2]).contains(r[0]) && (0...height-r[3]).contains(r[1])
        }
    }
    struct Layer: Codable {
        let id, group, pivot, image: String
        let parent: String?
        let z: Int
        var rect: [Int]
    }
    struct Image: Codable {
        let id: String
        let offset, length, width, height: Int
        let sha256: String
    }
    struct Region: Codable {
        let layer, mask, base, target, detail: String
        let rect: [Int]
        let travel: [Int]
        let lidModel: String?
    }
    struct Guard: Codable {
        let anchor, cover, fill: String
        let rect: [Int]
    }
    let format, packageID, sourceDigest, licenseRef: String
    let version, revision: Int
    let canvas: Canvas
    let anchors: [String:[Int]]
    let groups: [String:[String]]
    var layers: [Layer]
    var images: [Image]
    let regions: [String:Region]
    let guards: [Guard]
    let limits: [String:[Int]]
    var motionModel: String? = nil

    static func safeID(_ s: String) -> Bool {
        !s.isEmpty && s.utf8.count <= 80 && s.utf8.allSatisfy {
            (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 95
        }
    }

    func validate() throws {
        try require(format == "h-stage-v1" && version == 1 && revision > 0 &&
                    Self.safeID(packageID) && Self.safeID(licenseRef) && sourceDigest.count == 64 &&
                    sourceDigest.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }, "identity")
        let v = canvas.viewport
        try require((1024...3072).contains(canvas.width) &&
                    (1365...4096).contains(canvas.height) && abs(canvas.width*4 - canvas.height*3) <= 1 &&
                    canvas.cropEdges == ["bottom"] && canvas.contains(v) && abs(v[2]*4 - v[3]*3) <= 1, "canvas")
        let required = "root chest shoulderL shoulderR neck head crown lockL lockR starL dropL eyeL eyeR browL browR lipL lipR jaw"
        for id in required.split(separator:" ") { try require(anchors[String(id)] != nil, "missing anchor") }
        for (name,p) in anchors { try require(Self.safeID(name) && canvas.contains(p+[1,1]), "anchor") }
        if let model = motionModel {
            try require(model == "welded-v1" && anchors["ribbonL"] != nil,"motion model")
        }
        let controls = ["x","y","blink","mouth","brow","breath","head","hair","pendant"]
        try require(Set(limits.keys) == Set(controls), "channels")
        for (name,a) in limits {
            let low = ["blink","mouth"].contains(name) ? 0 : -1000
            try require(a.count == 4 && (low...0).contains(a[0]) && a[1] == 0 &&
                        (0...1000).contains(a[2]) && (1...100000).contains(a[3]), "limits")
        }
        try require((1...512).contains(images.count) && (1...512).contains(layers.count), "counts")
        var index = [String:Image](), offset = 0, size = 0
        for item in images {
            try require(Self.safeID(item.id) && index[item.id] == nil && item.offset == offset
                && (1...8*MiB).contains(item.length) && (1...canvas.width).contains(item.width)
                && (1...canvas.height).contains(item.height) && item.width*item.height <= 2097152, "image layout")
            index[item.id] = item
            offset += item.length
            size += item.width*item.height*4
        }
        try require(size <= 24*MiB, "decoded texture budget")
        var ids = Set<String>(), refs = Set<String>(), z = Set<Int>()
        let bands = ["optics":[4],"mouth":[5],"body":[1,2,3],"hair":[0,6,7]]
        try require(Set(groups.keys) == Set(bands.keys), "groups")
        for layer in layers {
            let r = layer.rect
            try require(canvas.contains(r) && Self.safeID(layer.id) && ids.insert(layer.id).inserted
                && anchors[layer.pivot] != nil && layer.z >= 0 && z.insert(layer.z).inserted
                && bands[layer.group]?.contains(layer.z/100) == true, "layer")
            if let parent = layer.parent {
                try require(parent != layer.id && ids.contains(parent), "parent must precede child")
            }
            try require(index[layer.image]?.width == r[2] && index[layer.image]?.height == r[3], "layer image")
            refs.insert(layer.image)
        }
        for (name,members) in groups {
            try require(!members.isEmpty && members.sorted() == layers.filter { $0.group == name }.map(\.id).sorted(), "membership")
        }
        func aligned(_ name: String, _ r: [Int]) throws {
            try require(index[name]?.width == r[2] && index[name]?.height == r[3], "plate extent")
            refs.insert(name)
        }
        try require(Set(regions.keys) == ["eyeL","eyeR","mouth"] && !guards.isEmpty, "regions")
        var prior = [CGRect]()
        for (name,a) in regions {
            let r = a.rect
            try require(canvas.contains(r) && a.travel.count == 2 && a.travel.allSatisfy { (0...12).contains($0) }
                && layers.contains { $0.id == a.layer && $0.group == (name == "mouth" ? "mouth" : "optics") },
                        "region")
            try require(a.lidModel == nil || (name != "mouth" && a.lidModel == "arc-v1"), "lid model")
            let rect = CGRect(x:r[0],y:r[1],width:r[2],height:r[3])
            try require(!prior.contains { $0.intersects(rect) }, "overlapping regions")
            prior.append(rect)
            for id in [a.mask,a.base,a.target,a.detail] { try aligned(id,r) }
        }
        for g in guards {
            try require(anchors[g.anchor] != nil && ids.contains(g.cover) && canvas.contains(g.rect), "guard")
            try aligned(g.fill,g.rect)
        }
        try require(refs == Set(index.keys), "unused images")
    }

    func canonical() throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        return try encoder.encode(self)
    }
}

struct Package {
    let stage: Stage
    let planes: [String:Pixels]
    static let magic = Data("HSTAGE1\n".utf8)

    static func compile(_ project: URL) throws -> Data {
        var m = try JSONDecoder().decode(Stage.self,
            from: snapshot(project.appendingPathComponent("stage.json"), 2*MiB))
        try require(m.layers.count <= 512 && m.images.isEmpty, "invalid project")
        var payload = Data()
        func add(_ name: String, _ r: [Int], crop: Bool) throws -> [Int] {
            try require(Stage.safeID(name) && m.canvas.width > 0 && m.canvas.width <= 3072
                && m.canvas.height > 0 && m.canvas.height <= 4096 && m.canvas.contains(r), "source")
            let file = project.appendingPathComponent(name+".png")
            let src = try Pixels(snapshot(file, 64*MiB), width:r[2], height:r[3])
            let b = crop ? try src.bounds() : [0,0,r[2],r[3]]
            try require(b[2]*b[3] <= 2097152 && m.images.count < 512, "plane exceeds budget")
            let png = try src.crop(b).encode()
            try require(png.count <= 8*MiB && payload.count+png.count <= 96*MiB, "payload too large")
            m.images.append(.init(id:name,offset:payload.count,length:png.count,
                                  width:b[2],height:b[3],sha256:digest(png)))
            payload.append(png)
            return [r[0]+b[0],r[1]+b[1],b[2],b[3]]
        }
        for i in m.layers.indices {
            let layer = m.layers[i]
            let cropped = try add(layer.image,layer.rect,crop:true)
            m.layers[i].rect = cropped
        }
        for key in m.regions.keys.sorted() {
            let a = m.regions[key]!
            for id in [a.mask,a.base,a.target,a.detail] { _ = try add(id,a.rect,crop:false) }
        }
        for g in m.guards { _ = try add(g.fill,g.rect,crop:false) }
        try m.validate()
        let json = try m.canonical()
        var n = UInt64(json.count).littleEndian
        var result = magic
        withUnsafeBytes(of:&n) { result.append(contentsOf:$0) }
        result.append(contentsOf:SHA256.hash(data:json))
        result.append(json)
        result.append(payload)
        try require(json.count <= 2*MiB && result.count <= 96*MiB, "package cap")
        return result
    }

    init(_ data: Data, signature: Data, trusted: Data) throws {
        let key = try P256.Signing.PublicKey(x963Representation:trusted)
        let sig = try P256.Signing.ECDSASignature(derRepresentation:signature)
        try require(key.isValidSignature(sig, for:data), "untrusted package")
        try require((49...96*MiB).contains(data.count) && data.prefix(8) == Self.magic, "header")
        let n = data[8..<16].reversed().reduce(UInt64(0)) { ($0 << 8) | UInt64($1) }
        try require(n <= 2*MiB && n <= data.count-48, "manifest length")
        let start = 48+Int(n), json = data.subdata(in:48..<start)
        try require(Data(SHA256.hash(data:json)) == data[16..<48], "manifest digest")
        let m = try JSONDecoder().decode(Stage.self,from:json)
        let canonical = try m.canonical()
        try require(canonical == json, "noncanonical manifest")
        try m.validate()
        let visible = Set(m.layers.map(\.image))
        var end = start, decoded = [String:Pixels]()
        for item in m.images {
            try require(end+item.length <= data.count, "short image")
            let png = data.subdata(in:end..<end+item.length)
            try require(digest(png) == item.sha256, "PNG digest")
            let p = try Pixels(png,width:item.width,height:item.height)
            if visible.contains(item.id) {
                let box = try p.bounds()
                try require(box == [0,0,p.w,p.h], "loose bounds")
            }
            decoded[item.id] = p
            end += item.length
        }
        try require(end == data.count, "trailing data")
        for region in m.regions.values where region.lidModel == "arc-v1" {
            guard let mask = decoded[region.mask] else { throw Failure("missing orbital mask") }
            for y in 0..<mask.h {
                for x in 0..<mask.w {
                    let i = 4*(y*mask.w+x)
                    let border = x == 0 || y == 0 || x == mask.w-1 || y == mask.h-1
                    try require(!border || mask.rgba[i+3] == 0, "unsealed orbital boundary")
                    try require(mask.rgba[i] == 0 || mask.rgba[i+3] == 255, "exposed iris")
                }
            }
        }
        stage = m
        planes = decoded
    }
}
