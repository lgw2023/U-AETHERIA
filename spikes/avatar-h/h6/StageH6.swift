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
    let resident: Int
    private let rig: Rig
    private let frame, patch, fixedEyes: MTLTexture
    private let textures: [String:MTLTexture]
    private let kernels: [String:MTLComputePipelineState]
    private let display, proof: MTLRenderPipelineState
    private let origin = SIMD2<Int32>(75,109)

    init(_ package: Package) throws {
        guard let gpu = MTLCreateSystemDefaultDevice(), let commands = gpu.makeCommandQueue(),
              let dir = Bundle.main.executableURL?.deletingLastPathComponent() else { throw Failure("Metal") }
        queue = commands
        stage = package.stage
        rig = try Rig(package.stage,gpu)
        let file = dir.appendingPathComponent("H6.metal")
        let lib = try gpu.makeLibrary(source:String(contentsOf:file,encoding:.utf8),options:nil)
        var states = [String:MTLComputePipelineState]()
        for name in ["clearStage","over","expression","cacheEyes","shapeFace"] {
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

        var total = 0
        func allocate(_ width: Int, _ height: Int, pixels: Pixels? = nil) throws -> MTLTexture {
            let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.rgba8Unorm,
                width:width,height:height,mipmapped:false)
            d.storageMode = pixels == nil ? .private : .shared
            d.usage = pixels == nil ? [.shaderRead,.shaderWrite] : .shaderRead
            try require(total + gpu.heapTextureSizeAndAlign(descriptor:d).size <= 24*MiB,"allocation cap")
            guard let t = gpu.makeTexture(descriptor:d) else { throw Failure("allocation") }
            total += t.allocatedSize
            try require(total <= 24*MiB,"resident cap")
            if let p = pixels {
                t.replace(region:MTLRegionMake2D(0,0,width,height),mipmapLevel:0,
                          withBytes:p.rgba,bytesPerRow:width*4)
            }
            return t
        }
        textures = try package.planes.mapValues { try allocate($0.w,$0.h,pixels:$0) }
        frame = try allocate(1000,1427)
        patch = try allocate(384,256)
        fixedEyes = try allocate(384,112)
        resident = total
        print("\(gpu.name) planes=\(textures.count) surface=\(frame.allocatedSize) patch=\(patch.allocatedSize) fixedEyes=\(fixedEyes.allocatedSize) resident=\(total)")
    }

    func encode(_ command: MTLCommandBuffer, _ output: MTLTexture, _ input: Pose,
                _ affect: Affect, audit: Bool) throws {
        var pose = stage.bounded(input)
        let natural = pose.blink
        pose.x += affect.gazeX
        pose.y += affect.gazeY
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
        dispatch("clearStage",frame.width,frame.height)
        for l in stage.layers.sorted(by: { $0.z < $1.z }) {
            var o = offset(l.rect)
            e.setBytes(&o,length:8,index:0)
            e.setTexture(textures[l.image],index:1)
            dispatch("over",l.rect[2],l.rect[3])
        }
        // The eyelid warp can read across the signed iris boundary. Outside
        // the aperture use an identically posed eye with no gaze translation.
        let guardGaze = (pose.x != 0 || pose.y != 0) && (affect.squeeze > 0 || affect.crescent > 0)
        func express(_ name: String, _ r: Stage.Region, fixed: Bool) {
            let mouth = name == "mouth"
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
        e.endEncoding()

        if affect != Affect() {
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
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = output
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].storeAction = .store
        let vertices = rig.vertices(pose)
        guard let buffer = output.device.makeBuffer(bytes:vertices,length:vertices.count*16),
              let draw = command.makeRenderCommandEncoder(descriptor:pass) else { throw Failure("skin") }
        var size = rig.size
        var rect = SIMD4(-Float(origin.x),-Float(origin.y),size.x,size.y)
            / SIMD4(Float(frame.width),Float(frame.height),Float(frame.width),Float(frame.height))
        draw.setRenderPipelineState(audit ? proof : display)
        draw.setVertexBytes(&rect,length:16,index:0)
        draw.setVertexBuffer(buffer,offset:0,index:1)
        draw.setVertexBytes(&size,length:8,index:2)
        draw.setFragmentTexture(frame,index:0)
        draw.drawIndexedPrimitives(type:.triangle,indexCount:rig.indices.count,indexType:.uint16,
                                   indexBuffer:rig.index,indexBufferOffset:0)
        draw.endEncoding()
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
