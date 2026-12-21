import Metal
import Foundation

func verifiedH01(_ file: URL, _ key: URL) throws -> Package {
    let data = try snapshot(file,96*MiB)
    let trusted = try snapshot(key,65)
    // Coordinates and protection masks below are valid for exactly this release.
    try require(digest(trusted) == "c0076fa5a542d3797371096ed1f730dc36acae1696e4eece77e02beffb0aabef",
                "unexpected issuer")
    try require(digest(data) == "c06bbfbdd041b3f1870350c4d00720ce5af85fd9604d5b6ad9492d56f01f552c",
                "expected H01 v1.0")
    return try Package(data,signature:snapshot(file.appendingPathExtension("sig"),128),trusted:trusted)
}

// Standalone encoder. No changes to StageRenderer, its callers or the signed format.
final class StageH6 {
    let queue: MTLCommandQueue
    let stage: Stage
    let resident, loading: Int
    let painted, hasSpeech: Bool
    let pages: [MTLTexture]
    private let cells: [String:Painted.Entry]
    private let rig: Rig
    private let stream: MTLBuffer
    private let layers: [Stage.Layer]
    private var meshKey, faceKey: Pose?
    private var expressionKey: Affect?
    private(set) var meshWrites = 0, compositions = 0

    func discard() {
        meshKey = nil
        faceKey = nil
        expressionKey = nil
    }
    private let frame, patch, fixedEyes: MTLTexture
    private let textures: [String:MTLTexture]
    private let kernels: [String:MTLComputePipelineState]
    private let display, proof: MTLRenderPipelineState
    private let origin = SIMD2<Int32>(75,109)

    init(_ package: Package, _ art: Painted? = nil) throws {
        painted = art != nil
        hasSpeech = art != nil
        cells = Dictionary(uniqueKeysWithValues:(art?.entries ?? []).map { ($0.key,$0) })
        guard let gpu = MTLCreateSystemDefaultDevice(), let commands = gpu.makeCommandQueue(),
              let dir = Bundle.main.executableURL?.deletingLastPathComponent() else { throw Failure("Metal") }
        queue = commands
        stage = package.stage
        rig = try Rig(package.stage,gpu)
        layers = package.stage.layers.sorted { $0.z < $1.z }
        guard let vertices = gpu.makeBuffer(length:rig.bind.count*16,options:.storageModeShared)
            else { throw Failure("vertex pool") }
        stream = vertices
        let file = dir.appendingPathComponent("H6.metal")
        let lib = try gpu.makeLibrary(source:String(contentsOf:file,encoding:.utf8),options:nil)
        var states = [String:MTLComputePipelineState]()
        for name in ["clearStage","over","expression","cacheEyes","shapeFace","paintFace","restoreFace"] {
            guard let fn = lib.makeFunction(name:name) else { throw Failure(name) }
            states[name] = try gpu.makeComputePipelineState(function:fn)
        }
        kernels = states
        func pipeline(_ fragment: String, _ format: MTLPixelFormat) throws -> MTLRenderPipelineState {
            let d = MTLRenderPipelineDescriptor()
            d.vertexFunction = lib.makeFunction(name:"skinVertex")
            d.fragmentFunction = lib.makeFunction(name:fragment)
            d.colorAttachments[0].pixelFormat = format
            return try gpu.makeRenderPipelineState(descriptor:d)
        }
        display = try pipeline("presentStage", Renderer.format)
        proof = try pipeline("auditStage", .rgba8Unorm)

        var total = rig.index.allocatedSize + vertices.allocatedSize
        func allocate(_ width: Int, _ height: Int, shared: Bool = false) throws -> MTLTexture {
            let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.rgba8Unorm,
                width:width,height:height,mipmapped:false)
            d.storageMode = shared ? .shared : .private
            d.usage = shared ? .shaderRead : [.shaderRead,.shaderWrite]
            try require(total + gpu.heapTextureSizeAndAlign(descriptor:d).size <= 35*MiB/2,"allocation cap \(total) + \(gpu.heapTextureSizeAndAlign(descriptor:d).size) \(width)x\(height)")
            guard let t = gpu.makeTexture(descriptor:d) else { throw Failure("allocation") }
            total += max(t.allocatedSize,gpu.heapTextureSizeAndAlign(descriptor:d).size)
            try require(total <= 35*MiB/2,"resident cap")
            return t
        }
        var uploaded = [String:MTLTexture]()
        let lips = stage.regions["mouth"]!
        for (key,source) in package.planes {
            if art != nil && (key == lips.base || key == lips.detail ||
                              key == lips.target) { continue }
            let left = key == stage.regions["eyeL"]!.target
            let eye = left || key == stage.regions["eyeR"]!.target
            let leftMask = key == stage.regions["eyeL"]!.mask
            let mask = leftMask || key == stage.regions["eyeR"]!.mask
            let pixels = eye ? try cleanLid(source,left:left)
                : (mask ? lidCoverage(source,left:leftMask) : source)
            uploaded[key] = try autoreleasepool {
                let texture = try allocate(pixels.w,pixels.h,shared:true)
                texture.replace(region:MTLRegionMake2D(0,0,pixels.w,pixels.h),mipmapLevel:0,
                                withBytes:pixels.rgba,bytesPerRow:pixels.w*4)
                return texture
            }
        }
        frame = try allocate(1000,1427)
        patch = try allocate(384,256)
        fixedEyes = try allocate(384,art == nil ? 112:256)
        loading = total
        if art != nil {
            let ids = layers.map(\.image)
            try require(Set(ids).count == ids.count,"duplicate layer")
            try Self.freeze(commands,frame,fixedEyes,layers,uploaded,states,origin)
            // The immutable body and occlusions now live on the composited
            // surface. Only the face needs restoration on a dirty frame.
            let checks = ids.map { id -> () -> Bool in
                let t = uploaded[id]
                return { [weak t] in t == nil }
            }
            for id in ids {
                guard let retired = uploaded.removeValue(forKey:id) else { throw Failure("missing layer") }
                total -= retired.allocatedSize
            }
            try require(checks.allSatisfy { $0() },"retained static layer")
        }
        textures = uploaded
        pages = try (art?.pages ?? []).map { page in
            let texture = try allocate(page.w,page.h,shared:true)
            page.bytes.withUnsafeBytes {
                texture.replace(region:MTLRegionMake2D(0,0,page.w,page.h),mipmapLevel:0,
                                withBytes:$0.baseAddress!,bytesPerRow:page.w*4)
            }
            return texture
        }
        resident = total
    }

    private static func freeze(_ queue: MTLCommandQueue, _ frame: MTLTexture, _ base: MTLTexture,
                               _ layers: [Stage.Layer], _ textures: [String:MTLTexture],
                               _ kernels: [String:MTLComputePipelineState], _ origin: SIMD2<Int32>) throws {
        try autoreleasepool {
            guard let cmd = queue.makeCommandBuffer(), let e = cmd.makeComputeCommandEncoder()
                else { throw Failure("base") }
            func run(_ name: String, _ w: Int, _ h: Int) {
                e.setComputePipelineState(kernels[name]!)
                e.dispatchThreads(MTLSizeMake(w,h,1),threadsPerThreadgroup:MTLSizeMake(16,8,1))
                e.memoryBarrier(scope:.textures)
            }
            e.setTexture(frame,index:0)
            run("clearStage",frame.width,frame.height)
            for layer in layers {
                var o = SIMD2(Int32(layer.rect[0]),Int32(layer.rect[1])) &- origin
                e.setBytes(&o,length:8,index:0)
                e.setTexture(textures[layer.image],index:1)
                run("over",layer.rect[2],layer.rect[3])
            }
            var start = SIMD2<Int32>(400,480) &- origin
            e.setBytes(&start,length:8,index:0)
            e.setTexture(base,index:1)
            run("cacheEyes",base.width,base.height)
            e.endEncoding()
            cmd.commit()
            cmd.waitUntilCompleted()
            try require(cmd.status == .completed,"neutral cache")
        }
    }

    // Exercise the real display pipeline and the first moving face before
    // starting the display link. This target is never presented or traced.
    func prepareDisplay() throws {
        try autoreleasepool {
            let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:Renderer.format,
                width:64,height:64,mipmapped:false)
            d.storageMode = .private
            d.usage = .renderTarget
            try require(resident + queue.device.heapTextureSizeAndAlign(descriptor:d).size <= 35*MiB/2,
                        "warmup budget")
            guard let target = queue.device.makeTexture(descriptor:d) else { throw Failure("warmup") }
            var score = Score()
            for tick in 0...14 { score.step(0,tick,painted:painted) }
            for face in [score.mix.current,Affect()] {
                guard let cmd = queue.makeCommandBuffer() else { throw Failure("warmup command") }
                try encode(cmd,target,Pose(),face,audit:false)
                cmd.commit()
                cmd.waitUntilCompleted()
                try require(cmd.status == .completed,"warmup GPU")
            }
            compositions = 0
            meshWrites = 0
        }
    }

    // E05/E11 move only vertically. With shoulders and all rotations at
    // zero, Rig.vertices reduces to these two signed binding coefficients.
    // Write directly to the fenced stream without a temporary vertex array.
    private func updateMesh(_ pose: Pose) {
        if pose == Pose(breath:pose.breath,nod:pose.nod) {
            let out = stream.contents().assumingMemoryBound(to:Rig.Vertex.self)
            let lift = -6 * Float(pose.breath), nod = 4 * Float(pose.nod)
            for (i,v) in rig.bind.enumerated() {
                let dy = v.body.y*lift + v.body.w*nod
                out[i] = Rig.Vertex(v.p.x,v.p.y+dy,v.p.x,v.p.y)
            }
        } else {
            rig.vertices(pose).withUnsafeBytes { bytes in
                stream.contents().copyMemory(from:bytes.baseAddress!,byteCount:bytes.count)
            }
        }
    }

    func checkVerticalMesh() throws {
        defer { discard() }
        for pose in [Pose(),Pose(breath:0.16),Pose(nod:-0.045),Pose(breath:-0.1,nod:0.03)] {
            updateMesh(pose)
            let expected = rig.vertices(pose)
            let actual = stream.contents().assumingMemoryBound(to:Rig.Vertex.self)
            try require(expected.indices.allSatisfy { actual[$0] == expected[$0] },"vertical mesh")
        }
    }

    // Exactly one writer. The caller fences against completion before reusing
    // the stream or the single composition surface.
    func encode(_ command: MTLCommandBuffer, _ output: MTLTexture, _ input: Pose,
                _ affect: Affect, audit: Bool) throws {
        let pose = stage.bounded(input)
        var geometry = pose
        geometry.x = 0; geometry.y = 0; geometry.blink = 0; geometry.mouth = 0; geometry.smile = 0
        if meshKey != geometry {
            updateMesh(geometry)
            meshKey = geometry
            meshWrites += 1
        }
        let face = Pose(x:pose.x,y:pose.y,blink:pose.blink,mouth:pose.mouth,smile:pose.smile)
        if faceKey != face || expressionKey != affect {
            try compose(command,face,affect)
            faceKey = face
            expressionKey = affect
            compositions += 1
        }
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = output
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].storeAction = .store
        guard let draw = command.makeRenderCommandEncoder(descriptor:pass) else { throw Failure("skin") }
        var size = rig.size
        var rect = SIMD4(-Float(origin.x),-Float(origin.y),size.x,size.y)
            / SIMD4(Float(frame.width),Float(frame.height),Float(frame.width),Float(frame.height))
        draw.setRenderPipelineState(audit ? proof : display)
        draw.setVertexBytes(&rect,length:16,index:0)
        draw.setVertexBuffer(stream,offset:0,index:1)
        draw.setVertexBytes(&size,length:8,index:2)
        draw.setFragmentTexture(frame,index:0)
        draw.drawIndexedPrimitives(type:.triangle,indexCount:rig.indices.count,indexType:.uint16,
                                   indexBuffer:rig.index,indexBufferOffset:0)
        draw.endEncoding()
    }

    private func compose(_ command: MTLCommandBuffer, _ input: Pose, _ affect: Affect) throws {
        // encode has already bounded the incoming pose.
        var pose = input
        let natural = pose.blink
        if let gaze = affect.trackedGaze {
            pose.x = gaze.x
            pose.y = gaze.y
        } else if affect.plate != 9 || (pose.x == 0 && pose.y == 0) {
            pose.x += affect.gazeX
            pose.y += affect.gazeY
        }
        pose.blink = max(natural,affect.lids)
        pose = stage.bounded(pose)
        guard let e = command.makeComputeCommandEncoder() else { throw Failure("composition") }
        func dispatch(_ name: String, _ width: Int, _ height: Int) {
            e.setComputePipelineState(kernels[name]!)
            e.dispatchThreads(MTLSizeMake(width,height,1),threadsPerThreadgroup:MTLSizeMake(16,8,1))
            e.memoryBarrier(scope:.textures)
        }
        func offset(_ r: [Int]) -> SIMD2<Int32> {
            SIMD2(Int32(r[0]),Int32(r[1])) &- origin
        }
        e.setTexture(frame,index:0)
        let cache = painted && (affect.plate > 0 || affect == Affect())
        var start = offset([400,480])
        if !painted {
            dispatch("clearStage",frame.width,frame.height)
            for l in layers {
                var o = offset(l.rect)
                e.setBytes(&o,length:8,index:0)
                e.setTexture(textures[l.image],index:1)
                dispatch("over",l.rect[2],l.rect[3])
            }
        } else {
            e.setBytes(&start,length:8,index:0)
            e.setTexture(fixedEyes,index:1)
            dispatch("restoreFace",patch.width,patch.height)
        }
        // The eyelid warp can read across the signed iris boundary. Outside
        // the aperture use an identically posed eye with no gaze translation.
        let guardGaze = !painted && (pose.x != 0 || pose.y != 0) && (affect.squeeze > 0 || affect.crescent > 0)
        func express(_ name: String, _ r: Stage.Region, fixed: Bool) {
            let mouth = name == "mouth"
            if painted && mouth { return }
            let drive = mouth ? pose.mouth : pose.blink
            let x = fixed ? 0 : Float(pose.x)*Float(r.travel[0])
            let y = fixed ? 0 : Float(pose.y)*Float(r.travel[1])
            if drive == 0 && (mouth ? pose.smile == 0 : x == 0 && y == 0) { return }
            let o = SIMD2<Float>(offset(r.rect)) - (fixed ? SIMD2<Float>(offset([400,520])) : .zero)
            let args = [SIMD4(o.x,o.y,x,y), SIMD4(Float(drive),mouth ? 1 : 0,Float(pose.smile),mouth ? 0 : 1)]
            args.withUnsafeBytes { e.setBytes($0.baseAddress!,length:$0.count,index:0) }
            for (i,key) in [r.mask,r.base,r.target,r.detail].enumerated() {
                e.setTexture(textures[key],index:i+1)
            }
            dispatch("expression",r.rect[2],r.rect[3])
        }
        if guardGaze {
            var start = offset([400,520])
            e.setBytes(&start,length:8,index:0)
            e.setTexture(fixedEyes,index:1)
            dispatch("cacheEyes",fixedEyes.width,fixedEyes.height)
            e.setTexture(fixedEyes,index:0)
            for (name,r) in stage.regions where name != "mouth" { express(name,r,fixed:true) }
            e.setTexture(frame,index:0)
        }
        for (name,r) in stage.regions { express(name,r,fixed:false) }
        if cache {
            func paint(_ key: String, _ gain: Double, _ region: String? = nil) {
                guard gain > 0, let cell = cells[key] else { return }
                let r = stage.regions[region ?? "mouth"]!
                let args = [cell.address,cell.limit,SIMD4(Int32(r.rect[0]),Int32(r.rect[1]),region == nil ? 0:1,Int32(affect.plate))]
                args.withUnsafeBytes { e.setBytes($0.baseAddress!,length:$0.count,index:0) }
                var w = Float(min(1,gain))
                e.setBytes(&w,length:4,index:1)
                e.setTexture(pages[cell.page],index:1)
                e.setTexture(textures[r.mask],index:2)
                e.setTexture(fixedEyes,index:3)
                dispatch("paintFace",cell.w,cell.h)
            }
            let a = affect.amount, id = String(affect.plate)
            let strength = a*max(0,1-natural*20)
            paint("blush",affect.blush)
            paint("R"+id,a)
            paint("L"+id,a)
            paint("r"+id,strength,"eyeR")
            paint("l"+id,strength,"eyeL")
            if !affect.muted && pose.mouth == 0 { paint("m"+id,a,"mouth") }
            if pose.mouth > 0 {
                // Energy-only callers use parted. Explicit speech keeps its own slot.
                let slot = Painted.speech.indices.contains(affect.phoneme) ? affect.phoneme : 1
                paint("s"+Painted.speech[slot],1,"mouth")
            }
        }
        e.endEncoding()

        if !cache && affect != Affect() {
            let o = offset([400,480])
            guard let copy = command.makeBlitCommandEncoder() else { throw Failure("snapshot") }
            copy.copy(from:frame,sourceSlice:0,sourceLevel:0,sourceOrigin:MTLOriginMake(Int(o.x),Int(o.y),0),
                      sourceSize:MTLSizeMake(patch.width,patch.height,1),to:patch,destinationSlice:0,
                      destinationLevel:0,destinationOrigin:MTLOriginMake(0,0,0))
            copy.endEncoding()
            guard let face = command.makeComputeCommandEncoder() else { throw Failure("face") }
            face.setComputePipelineState(kernels["shapeFace"]!)
            face.setTexture(frame,index:0)
            face.setTexture(patch,index:1)
            face.setTexture(fixedEyes,index:5)
            for (i,id) in ["eyeR","eyeL","mouth"].enumerated() {
                face.setTexture(textures[stage.regions[id]!.mask],index:i+2)
            }
            // A natural closure always resolves to the original closed plate.
            let arc = affect.crescent * affect.lids * (1-natural)
            let squeeze = affect.squeeze * (1-pose.blink)
            let corners = affect.corners * (1-0.8*pose.mouth)
            let args = [SIMD4(Float(o.x),Float(o.y),Float(squeeze),Float(arc)),
                        SIMD4(Float(affect.left),Float(affect.right),Float(affect.inner),Float(corners)),
                        SIMD4(Float(affect.blush),guardGaze ? 1 : 0,0,0)]
            args.withUnsafeBytes { face.setBytes($0.baseAddress!,length:$0.count,index:0) }
            face.dispatchThreads(MTLSizeMake(patch.width,patch.height,1),threadsPerThreadgroup:MTLSizeMake(16,8,1))
            face.endEncoding()
        }
    }

    func sample(_ pose: Pose, _ affect: Affect, width w: Int = 1152) throws -> Pixels {
        // Bound autoreleased command buffers to one readback, even when
        // the audit holds two CPU images for a differential comparison.
        try autoreleasepool { try readback(pose,affect,w) }
    }

    private func readback(_ pose: Pose, _ affect: Affect, _ w: Int) throws -> Pixels {
        let h = w*4/3
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.rgba8Unorm,width:w,height:h,mipmapped:false)
        d.usage = .renderTarget
        d.storageMode = .shared
        try require(resident + queue.device.heapTextureSizeAndAlign(descriptor:d).size <= 24*MiB,"readback preflight")
        guard let c = queue.makeCommandBuffer(), let t = queue.device.makeTexture(descriptor:d)
            else { throw Failure("readback") }
        try require(resident+t.allocatedSize <= 24*MiB,"including audit readback")
        try encode(c,t,pose,affect,audit:true)
        c.commit()
        c.waitUntilCompleted()
        try require(c.status == .completed,"GPU error")
        var bytes = [UInt8](repeating:0,count:4*w*h)
        t.getBytes(&bytes,bytesPerRow:4*w,from:MTLRegionMake2D(0,0,w,h),mipmapLevel:0)
        return Pixels(w:w,h:h,rgba:bytes)
    }
}
