import Metal
import Foundation

func rejects(_ test: () throws -> Void) throws {
    do { try test() } catch is Failure { return }
    throw Failure("expected rejection")
}

func contracts() throws {
    try require(MouthSlot.allCases.map(\.rawValue) == ["closed","parted","A","I","U","E","O","E03","E08"],
                "slot order")
    try require(Set(PlateRole.order).count == 58,"incomplete expression set")
    var ledger = Ledger()
    try ledger.add(Ledger.steady)
    try rejects { try ledger.add(1) }
    try rejects { try ledger.begin(old:1,new:Int.max,staging:0) }
    try rejects { try ledger.begin(old:MiB,new:MiB,staging:MiB/2+1) }
    try ledger.begin(old:MiB,new:MiB,staging:MiB/2)
    try rejects { try ledger.reclaimed() }
    try ledger.completed(cancel:true)
    try rejects { try ledger.add(1) }
    try ledger.reclaimed()
    try require(ledger.high == Ledger.peak && 24*MiB-ledger.high >= 5*MiB,"headroom")
    try rejects { _ = try Tile(Pixels(w:1,h:1,rgba:[0,0,0,0]),.blush) }
    try rejects { _ = try Tile(Pixels(w:97,h:1,rgba:Array(repeating:255,count:388)),.mouth(.A)) }
}

func synthetic(_ role: PlateRole, _ code: UInt8) throws -> Tile {
    let (w,h) = role.extent
    var p = Pixels(w:w+6,h:h+4,rgba:Array(repeating:0,count:(w+6)*(h+4)*4))
    for y in 2..<h+2 {
        for x in 3..<w+3 {
            let j = 4*(y*p.w+x)
            p.rgba[j] = code
            p.rgba[j+1] = UInt8(truncatingIfNeeded:x)
            p.rgba[j+2] = UInt8(y)
            p.rgba[j+3] = 255
        }
    }
    let tile = try Tile(p,role)
    try require(tile.origin == SIMD2(3,2) && tile.pixels.w == w && tile.pixels.h == h,"tight bounds")
    return tile
}

func verify(_ page: Sheet, _ texture: MTLTexture) throws {
    for e in page.entries {
        let pixels = e.tile.pixels
        var bytes = [UInt8](repeating:0,count:pixels.rgba.count)
        texture.getBytes(&bytes,bytesPerRow:pixels.w*4,
                         from:MTLRegionMake2D(e.x,e.y,pixels.w,pixels.h),mipmapLevel:0)
        try require(bytes == pixels.rgba,"tile mismatch")
    }
}

func exercise(_ p: Package) throws {
    guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue()
        else { throw Failure("GPU") }
    var ledger = Ledger()
    let rig = try Rig(p.stage,device)
    try ledger.add(rig.index.allocatedSize)
    guard let stream = device.makeBuffer(length:rig.bind.count*16,options:.storageModeShared)
        else { throw Failure("stream") }
    try ledger.add(stream.allocatedSize)
    var common = [MTLTexture]()
    defer { withExtendedLifetime((common,rig,stream)) {} }
    func descriptor(_ w: Int, _ h: Int, _ shared: Bool) -> MTLTextureDescriptor {
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.rgba8Unorm,width:w,height:h,mipmapped:false)
        d.storageMode = shared ? .shared : .private
        d.usage = shared ? .shaderRead : [.shaderRead,.shaderWrite]
        return d
    }
    func allocate(_ w: Int, _ h: Int, _ bytes: [UInt8]? = nil) throws -> MTLTexture {
        let d = descriptor(w,h,bytes != nil)
        let reservation = device.heapTextureSizeAndAlign(descriptor:d).size
        try require(reservation <= Ledger.steady-ledger.live,"preflight")
        guard let texture = device.makeTexture(descriptor:d) else { throw Failure("texture") }
        try ledger.add(max(texture.allocatedSize,reservation))
        if let bytes {
            texture.replace(region:MTLRegionMake2D(0,0,w,h),mipmapLevel:0,withBytes:bytes,bytesPerRow:w*4)
        }
        return texture
    }
    // No v1 eye or lip region texture is allocated here. Keep the signed
    // neutral layers, including their occlusion order, and all guard planes.
    let replaced = Set(p.stage.regions.values.flatMap { [$0.mask,$0.base,$0.target,$0.detail] })
    try require(replaced.count == 12 && replaced.isDisjoint(with:p.stage.layers.map(\.image)),"alias")
    for (key,image) in p.planes where !replaced.contains(key) {
        common.append(try allocate(image.w,image.h,image.rgba))
    }
    for (w,h) in [(1000,1427),(384,256),(384,112)] { common.append(try allocate(w,h)) }
    print(device.name,"common",common.count,"with geometry",ledger.live)
    // Preserve the natural v1 track in registered atlas cells. v2 mouth
    // replaces the three old mouth sources. Mask samples stay on their own page.
    var eyes = [Tile](), masks = [Tile]()
    for name in ["eyeL","eyeR","mouth"] {
        let r = p.stage.regions[name]!
        let left = name == "eyeL"
        let mask = p.planes[r.mask]!
        masks.append(Tile(registered:name == "mouth" ? mask : lidCoverage(mask,left:left)))
        if name != "mouth" {
            eyes.append(Tile(registered:p.planes[r.base]!))
            eyes.append(Tile(registered:p.planes[r.detail]!))
            eyes.append(Tile(registered:try cleanLid(p.planes[r.target]!,left:left)))
        }
    }
    let ink = try PlateRole.order.enumerated().map { try synthetic($1,UInt8($0+1)) }
    let pages = try [eyes,masks,Array(ink.prefix(24)),Array(ink.dropFirst(24))].map(Sheet.init)
    var textures = [MTLTexture]()
    for page in pages {
        try autoreleasepool {
            let image = page.raster()
            let texture = try allocate(image.w,image.h,image.rgba)
            try verify(page,texture)
            textures.append(texture)
            print("page",image.w,image.h,page.entries.count,texture.allocatedSize,ledger.live)
        }
    }
    // Force the largest page through a real GPU copy. Keep the old page
    // bound through completion and test cancellation as well as publication.
    let page = pages[2]
    for cancel in [true,false] {
        weak var retired: AnyObject?
        weak var temporary: AnyObject?
        try autoreleasepool {
            let active = textures[2]
            let d = descriptor(page.width,page.height,true)
            let size = max(device.heapTextureSizeAndAlign(descriptor:d).size,active.allocatedSize)
            let length = page.width*page.height*4
            let stageSize = device.heapBufferSizeAndAlign(length:length,options:.storageModeShared).size
            try ledger.begin(old:size,new:size,staging:stageSize)
            guard let next = device.makeTexture(descriptor:d),
                  let buffer = device.makeBuffer(length:length,options:.storageModeShared),
                  let command = queue.makeCommandBuffer(), let blit = command.makeBlitCommandEncoder()
                else { throw Failure("staging") }
            try require(next.allocatedSize <= size && buffer.allocatedSize <= stageSize,"unexpected alignment")
            let pixels = page.raster()
            pixels.rgba.withUnsafeBytes { buffer.contents().copyMemory(from:$0.baseAddress!,byteCount:length) }
            blit.copy(from:buffer,sourceOffset:0,sourceBytesPerRow:page.width*4,sourceBytesPerImage:length,
                      sourceSize:MTLSizeMake(page.width,page.height,1),to:next,destinationSlice:0,
                      destinationLevel:0,destinationOrigin:MTLOriginMake(0,0,0))
            blit.endEncoding()
            command.commit()
            try rejects { try ledger.begin(old:size,new:size,staging:stageSize) }
            command.waitUntilCompleted()
            try require(command.status == .completed,"copy")
            try verify(page,next)
            try ledger.completed(cancel:cancel)
            retired = cancel ? next : active
            temporary = buffer
            if !cancel { textures[2] = next }
            try rejects { try ledger.begin(old:size,new:size,staging:stageSize) }
            print("switch",cancel ? "cancel":"publish",size,stageSize,ledger.high)
        }
        try require(retired == nil && temporary == nil,"retained upload")
        try ledger.reclaimed()
        try verify(page,textures[2])
    }
    withExtendedLifetime(textures) {}
    print("PASS steady",ledger.live,"peak",ledger.high,"reserve",24*MiB-ledger.high)
}

do {
    try contracts()
    let args = CommandLine.arguments
    umask(0o077)
    try require([3,5,6,7,8].contains(args.count),"H6Atlas AVATAR PIN [--pack|--speech MASTER LIST OUT VAULT]")
    func file(_ i: Int) -> URL { URL(fileURLWithPath:args[i]).standardizedFileURL }
    let p = try verifiedH01(file(1),file(2))
    if args.count == 8 {
        try require(["--pack","--speech"].contains(args[3]),"operation")
        try slice(p,file(4),file(5),file(6),file(7),audio:args[3] == "--speech")
    } else if args.count == 7 {
        try require(args[3] == "--proof","proof")
        try artProof(p,Painted.load(args[4],args[5],p.stage),file(6))
    } else if args.count == 6 {
        try replaceTest(p,Painted.load(args[3],args[5],p.stage),Painted.load(args[4],args[5],p.stage))
    } else if args.count == 5 {
        let art = try Painted.load(args[3],args[4],p.stage)
        print("verified",art.entries.count)
    } else { try exercise(p) }
} catch {
    print(error)
    exit(1)
}
