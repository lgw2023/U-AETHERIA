import Foundation
import CryptoKit

private struct Selection: Decodable {
    let path, sha256: String
    let width, height: Int
}

private struct Cut {
    let pixels: Pixels
    let x,y: Int
}

// Offline only. All coordinates after registration are H01 canvas pixels.
// Never paste a face, a fringe, or any alpha from an input sheet.
func slice(_ p: Package, _ master: URL, _ selection: URL, _ out: URL, _ vault: URL, audio: Bool) throws {
    let data = try snapshot(master,16*MiB)
    try require(digest(data) == "6ffdddb26cff5f2867965c99d5f58b84a0871fd3a3fc63851fa8313aa2508636","different master")
    let skin = try Pixels(data,width:1152,height:1536)
    let list = try JSONDecoder().decode([String:Selection].self,from:snapshot(selection,16384))
    var sources = [String:String](), cuts = [String:Cut]()
    func read(_ key: String, _ w: Int, _ h: Int) throws -> Pixels {
        guard let item = list[key] else { throw Failure("missing sheet") }
        let parts = item.path.split(separator:"/")
        try require(!item.path.hasPrefix("/") && parts.count == 2,"relative selection")
        try require(parts.count == 2 && parts.first == (key == "C2" ? "C2-重绘" : Substring(key))
                    && parts.last!.hasSuffix(".png") && item.width == w && item.height == h,"sheet revision")
        let bytes = try snapshot(selection.deletingLastPathComponent().appendingPathComponent(item.path),16*MiB)
        try require(digest(bytes) == item.sha256,"sheet digest")
        sources[key] = item.sha256
        var raw = [UInt8](repeating:0,count:w*h*4)
        let ok = bytes.withUnsafeBytes { readRGBA($0.baseAddress,bytes.count,Int32(w),Int32(h),&raw) }
        try require(ok == 1,"sheet decode")
        return Pixels(w:w,h:h,rgba:raw)
    }
    func fade(_ x: Double) -> Double {
        let t = max(0,min(1,x))
        return t*t*(3-2*t)
    }
    func cut(_ key: String, _ image: Pixels, _ rect: [Int],
             _ at: (Int,Int)->(Double,Double), _ cover: (Int,Int)->Double) throws {
        let w = rect[2], h = rect[3]
        var raw = Pixels(w:w,h:h,rgba:Array(repeating:0,count:w*h*4))
        for j in 0..<h {
            for i in 0..<w {
                let x = rect[0]+i, y = rect[1]+j
                let eye = key.first == "r" || key.first == "l"
                let edge = min(fade(Double(min(i,w-1-i))/5),fade(Double(min(j,h-1-j))/5))
                let weight = edge*cover(x,y)
                if weight <= 0 { continue }
                let (u,v) = at(x,y)
                let a = Int(floor(u)), b = Int(floor(v))
                try require(a >= 0 && a+1 < image.w && b >= 0 && b+1 < image.h,"registration")
                let f = u-Double(a), g = v-Double(b)
                let d = (j*w+i)*4
                for c in 0..<3 {
                    let s = (b*image.w+a)*4+c
                    func row(_ offset: Int) -> Double {
                        Double(image.rgba[s+offset])*(1-f)+Double(image.rgba[s+offset+4])*f
                    }
                    raw.rgba[d+c] = UInt8((row(0)*(1-g)+row(image.w*4)*g).rounded())
                }
                raw.rgba[d+3] = UInt8((weight*255).rounded())
                if eye && y >= 600 {
                    // Balance pale lower-lid skin into the original cheek without
                    // copying lower lashes back into the E04 clean plate.
                    let s = (619*skin.w+x)*4
                    let amount = fade(Double(y-600)/16)*fade((Double(raw.rgba[d+1])-172)/42)
                    if skin.rgba[s] > 220 && skin.rgba[s+1] > 175 {
                        for c in 0..<3 {
                            raw.rgba[d+c] = UInt8((Double(raw.rgba[d+c])*(1-amount)
                                                 + Double(skin.rgba[s+c])*amount).rounded())
                        }
                    }
                }
                if key.first == "R" || key.first == "L" {
                    // A shifted fringe must not be copied into the skin gap.
                    let right = key.first == "R"
                    let lo = (right ? 479.0:648.0) + (right ? -0.42:0.14)*Double(y-509)
                    let hi = (right ? 509.0:699.0) + (right ? 0.16:0.48)*Double(y-509)
                    let area = fade((Double(x)-lo+3)/6)*fade((hi-Double(x)+3)/6)
                    let band = fade(Double(y-490)/9)*fade(Double(528-y)/4)
                    raw.rgba[d+3] = UInt8((255*area*band).rounded())
                }
                if key == "blush" {
                    // Exclude hair and lashes. Preserve the painted pigment;
                    // transparency is driven by the source, not a radial tint.
                    let red = Double(raw.rgba[d]), green = Double(raw.rgba[d+1])
                    let ink = fade((red-green-17)/24)*fade((red-205)/35)
                    raw.rgba[d+3] = UInt8((weight*ink*255).rounded())
                }
            }
        }
        let r = try raw.bounds()
        cuts[key] = Cut(pixels:raw.crop(r),x:rect[0]+r[0],y:rect[1]+r[1])
    }

    func lip(_ key: String, _ img: Pixels, _ cx: Double, _ cy: Double, _ scale: Double) throws {
        try cut(key,img,[538,681,98,47],{ x,y in
            (cx+Double(x-587)*scale,cy+Double(y-704)*scale)
        },{_,_ in 1})
    }
    let mouthCenters = [(280,360),(282,368),(281,371),(281,365),(268,364),(268,364),
                        (268,364),(268,365),(281,361),(280,364)]
    for (k,name) in ["A","B","C1"].enumerated() {
        let w = k == 2 ? 935 : 661, h = k == 2 ? 841 : 595
        let image = try read(name,w*2,k == 2 ? h : 2*h)
        for n in 0..<(k == 2 ? 2 : 4) {
            let index = 4*k+n, id = Painted.ids[index]
            let cell = image.crop([(n%2)*w,(n/2)*h,w,h])
            let scale = Double(w)/524
            for left in [false,true] {
                let eye = left ? 676 : 493
                let center = [[188,369],[175,355],[190,362]][k][left ? 1:0]
                let yShift = [1,-3,-5][k]
                let ratio = [1.036,1.003,0.97][k]
                try cut((left ? "l":"r")+String(id),cell,[left ? 620:410,left ? 528:531,140,89],
                        { x,y in
                    let outer = Double((x-eye)*(left ? 1:-1))
                    let wing = fade((outer-33)/39)
                    let anchor = [id == 4 ? 9.0 : id == 12 ? 4.0 : 2.0,0,-2][k]
                    // Bring the fold into the fixed inner canthus at the
                    // protected edge. Keep the lash and aperture in place.
                    let join = left && [4,9,12].contains(id) ?
                        fade(Double(721-x)/63)*fade(Double(562-y)/19)*10.5 : 0.0
                    let x0 = Double(center)+Double(x-eye)*ratio
                    return (x0*scale,(Double(y-336+yShift)+wing*anchor+join)*scale)
                },{ x,y in
                    guard id == 9 else { return 1 }
                    // E09: remove the painted pupil and its highlights from the
                    // aperture. Only the independently moving signed iris shows.
                    let dx = Double(x-eye)*(left ? -1:1)
                    let rim = 566.0+dx*dx*0.004+dx*0.08
                    return fade((rim-Double(y)+1.0)/2.5)
                })
                let bx = left ? 677:490
                try cut((left ? "L":"R")+String(id),cell,[bx-45,490,91,39],{ x,y in
                    let dx = Double(x-bx)
                    let pos = (left ? [367.0,356.0,365.0] : [182.0,169.0,187.0])[k]
                    return ((pos+dx*0.84)*scale,Double(y-340-(id == 8 ? 10 : 0)+(id == 7 && left ? 3:0))*scale)
                },{ _,_ in 1 })
            }
            let center = mouthCenters[index]
            try lip("m"+String(id),cell,Double(center.0)*scale,Double(center.1)*scale,scale)
            if id == 9 {
                try cut("blush",cell,[448,611,279,61],{ x,y in
                    (Double(x-321+14)*scale,Double(y-336+2)*scale)
                },{ x,y in
                    let u = Double(x-(x>586 ? 670:505))/57, v = Double(y-(x>586 ? 638:641))/31
                    let s = (y*skin.w+x)*4
                    return fade((1-u*u-v*v)*2)*fade((Double(skin.rgba[s])-220)/30)
                })
            }
        }
    }
    if audio { try speechCuts(try read("C2",1448,1086),lip) }
    else {
        for slot in Painted.speech {
            cuts["s"+slot] = Cut(pixels:Pixels(w:96,h:45,rgba:Array(repeating:0,count:96*45*4)),x:539,y:682)
        }
    }
    var entries = [Painted.Entry](), pages = [Painted.Page]()
    for (i,group) in Painted.groups().enumerated() {
        let tiles = try group.map { key -> Tile in
            guard let c = cuts[key] else { throw Failure("missing cut") }
            return Tile(registered:c.pixels)
        }
        let page = try Sheet(tiles)
        let pix = page.raster()
        pages.append(.init(w:pix.w,h:pix.h,bytes:Data(pix.rgba)))
        for (key,e) in zip(group,page.entries) {
            let c = cuts[key]!
            entries.append(.init(key:key,page:i,u:e.x,v:e.y,x:c.x,y:c.y,w:c.pixels.w,h:c.pixels.h))
        }
        print("page",i,pix.w,pix.h,group.count)
    }
    let art = Painted(format:"h-stage-v2",base:p.stage.sourceDigest,slots:Painted.speech,sources:sources,pages:pages,entries:entries)
    try art.validate(p.stage)
    let encoder = PropertyListEncoder()
    encoder.outputFormat = .binary
    let packed = try encoder.encode(art)
    for url in [out,vault] {
        var dir = url.deletingLastPathComponent().resolvingSymlinksInPath()
        var st = stat()
        try require(lstat(dir.path,&st) == 0 && st.st_uid == getuid() && st.st_mode & 0o077 == 0,"private directory")
        while dir.path != "/" {
            try require(!FileManager.default.fileExists(atPath:dir.appendingPathComponent(".git").path),"outside Git")
            dir.deleteLastPathComponent()
        }
    }
    let key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation:snapshot(vault,4096))
    try require(digest(key.publicKey.x963Representation) == Painted.issuer,"unexpected H6 key")
    let sig = try key.signature(for:packed).derRepresentation
    let side = out.appendingPathExtension("sig")
    try sig.write(to:side,options:.withoutOverwriting)
    do { try packed.write(to:out,options:.withoutOverwriting) }
    catch { try? FileManager.default.removeItem(at:side); throw error }
    print("h-stage-v2",packed.count,digest(packed))
}

// Fourth lower-face board. Full-width thirds are rounded independently.
// The lip seam is registered from the nose and chin, not the previous macro grid.
private func speechCuts(_ board: Pixels, _ lip: (String,Pixels,Double,Double,Double)throws->Void) throws {
    let centers = [(244,163),(726,162),(1207,162),(245,523),(725,525),(1208,524),
                   (244,890),(727,887),(1208,892)]
    for (i,c) in centers.enumerated() {
        try lip("s"+Painted.speech[i],board,Double(c.0),Double(c.1),1.75)
    }
}
