import Metal
import Foundation

final class StageRenderer {
    let stage: Stage
    private let frame: MTLTexture
    private let textures: [String:MTLTexture]
    private let kernels: [String:MTLComputePipelineState]
    private let display: MTLRenderPipelineState
    private let skin, proof: MTLRenderPipelineState
    let rig: Rig?
    let allocated: Int
    private let left, top: Int
    var resident: Int { allocated + frame.allocatedSize }

    init(_ package: Package, device: MTLDevice) throws {
        stage = package.stage
        rig = stage.motionModel == nil ? nil : try Rig(stage,device)
        var atlas = [String:MTLTexture]()
        var bytes = 0
        for (name,p) in package.planes {
            let desc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.rgba8Unorm,
                width:p.w,height:p.h,mipmapped:false)
            desc.storageMode = .shared
            desc.usage = .shaderRead
            try require(bytes+device.heapTextureSizeAndAlign(descriptor:desc).size <= 24*MiB,
                        "aligned texture budget")
            guard let t = device.makeTexture(descriptor:desc) else { throw Failure("texture") }
            bytes += t.allocatedSize
            try require(bytes <= 24*MiB, "resident texture budget")
            t.replace(region:MTLRegionMake2D(0,0,p.w,p.h),mipmapLevel:0,withBytes:p.rgba,bytesPerRow:p.w*4)
            atlas[name] = t
        }
        allocated = bytes
        textures = atlas
        // A single shared, tightly bounded straight sRGB surface. The same
        // surface drives both the window and exact native-resolution readback.
        let boxes = stage.layers.map(\.rect) + stage.guards.map(\.rect) + stage.regions.values.map(\.rect)
        left = boxes.map { $0[0] }.min()!
        top = boxes.map { $0[1] }.min()!
        let width = boxes.map { $0[0]+$0[2] }.max()! - left
        let height = boxes.map { $0[1]+$0[3] }.max()! - top
        let desc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.rgba8Unorm,width:width,
                                                            height:height,mipmapped:false)
        desc.storageMode = .private
        desc.usage = [.shaderRead,.shaderWrite]
        try require(bytes+device.heapTextureSizeAndAlign(descriptor:desc).size <= 24*MiB, "composition budget")
        guard let target = device.makeTexture(descriptor:desc),
              let file = (Bundle.main.bundleURL.pathExtension == "app" ? Bundle.main.resourceURL :
                          Bundle.main.executableURL?.deletingLastPathComponent())?.appendingPathComponent("Stage.metal")
            else { throw Failure("composition surface") }
        try require(bytes+target.allocatedSize <= 24*MiB, "total texture budget")
        frame = target
        #if NATIVE_LIBRARIES
        let lib = try nativeLibrary(device,file)
        #else
        let lib = try device.makeLibrary(source:String(contentsOf:file,encoding:.utf8),options:nil)
        #endif
        var states = [String:MTLComputePipelineState]()
        for name in ["clearStage","over","expression","straight"] {
            guard let fn = lib.makeFunction(name:name) else { throw Failure(name) }
            states[name] = try device.makeComputePipelineState(function:fn)
        }
        kernels = states
        let pipeline = MTLRenderPipelineDescriptor()
        pipeline.colorAttachments[0].pixelFormat = Renderer.format
        pipeline.vertexFunction = lib.makeFunction(name:"presentVertex")
        pipeline.fragmentFunction = lib.makeFunction(name:"presentStage")
        display = try device.makeRenderPipelineState(descriptor:pipeline)
        pipeline.vertexFunction = lib.makeFunction(name:"skinVertex")
        skin = try device.makeRenderPipelineState(descriptor:pipeline)
        pipeline.fragmentFunction = lib.makeFunction(name:"auditStage")
        pipeline.colorAttachments[0].pixelFormat = .rgba8Unorm
        proof = try device.makeRenderPipelineState(descriptor:pipeline)
    }

    private func composite(_ command: MTLCommandBuffer, _ pose: Pose, _ smile: Double,
                           uncover: Stage.Guard? = nil, readback: MTLTexture? = nil) throws {
        guard let e = command.makeComputeCommandEncoder() else { throw Failure("encoder") }
        defer { e.endEncoding() }
        func dispatch(_ name: String, _ width: Int, _ height: Int) {
            e.setComputePipelineState(kernels[name]!)
            e.dispatchThreads(MTLSizeMake(width,height,1),threadsPerThreadgroup:MTLSizeMake(16,8,1))
            e.memoryBarrier(scope:.textures)
        }
        e.setTexture(frame,index:0)
        dispatch("clearStage",frame.width,frame.height)
        func draw(_ image: String, _ r: [Int]) {
            var origin = SIMD2<UInt32>(UInt32(r[0]-left),UInt32(r[1]-top))
            e.setBytes(&origin,length:8,index:0)
            e.setTexture(textures[image],index:1)
            dispatch("over",r[2],r[3])
        }
        // Peel tests expose one occlusion plate at a time. No fill contributes to rest.
        if let g = uncover { draw(g.fill,g.rect) }
        for layer in stage.layers.sorted(by: { $0.z < $1.z }) where layer.id != uncover?.cover {
            draw(layer.image,layer.rect)
        }
        func clamp(_ value: Double, _ key: String) -> Float {
            let a = stage.limits[key]!
            return value.isFinite ? Float(max(Double(a[0])/1000,min(value,Double(a[2])/1000))) : 0
        }
        for (name,r) in stage.regions {
            let mouth = name == "mouth"
            let drive = mouth ? clamp(pose.mouth,"mouth") : clamp(pose.blink,"blink")
            let x = clamp(pose.x,"x")*Float(r.travel[0]), y = clamp(pose.y,"y")*Float(r.travel[1])
            if drive == 0 && (mouth ? smile == 0 : (x == 0 && y == 0)) { continue }
            let args = [SIMD4(Float(r.rect[0]-left),Float(r.rect[1]-top),x,y),
                        SIMD4(drive,mouth ? 1 : 0,Float(min(1,max(0,smile))),r.lidModel == "arc-v1" ? 1 : 0)]
            args.withUnsafeBytes { e.setBytes($0.baseAddress!,length:$0.count,index:0) }
            for (i,key) in [r.mask,r.base,r.target,r.detail].enumerated() {
                e.setTexture(textures[key],index:i+1)
            }
            dispatch("expression",r.rect[2],r.rect[3])
        }
        if let output = readback {
            e.setTexture(output,index:1)
            var origin = SIMD2<UInt32>(UInt32(left),UInt32(top))
            e.setBytes(&origin,length:8,index:0)
            dispatch("straight",output.width,output.height)
        }
    }

    func present(_ command: MTLCommandBuffer, _ target: MTLTexture, _ pose: Pose) throws {
        let p = stage.bounded(pose)
        try composite(command,p,p.smile)
        try draw(command,target,p,audit:false)
    }

    private func draw(_ command: MTLCommandBuffer, _ target: MTLTexture, _ pose: Pose, audit: Bool) throws {
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = target
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].clearColor = MTLClearColorMake(0,0,0,0)
        pass.colorAttachments[0].storeAction = .store
        guard let e = command.makeRenderCommandEncoder(descriptor:pass) else { throw Failure("display") }
        let r = stage.canvas.viewport
        var viewport = SIMD4<Float>(Float(r[0]-left),Float(r[1]-top),Float(r[2]),Float(r[3]))
            / SIMD4(Float(frame.width),Float(frame.height),Float(frame.width),Float(frame.height))
        defer { e.endEncoding() }
        e.setVertexBytes(&viewport,length:16,index:0)
        e.setFragmentTexture(frame,index:0)
        if let rig = rig {
            let vertices = rig.vertices(pose)
            guard let buffer = target.device.makeBuffer(bytes:vertices,length:vertices.count*16)
                else { throw Failure("skin vertices") }
            var canvas = rig.size
            e.setRenderPipelineState(audit ? proof : skin)
            e.setVertexBuffer(buffer,offset:0,index:1)
            e.setVertexBytes(&canvas,length:8,index:2)
            e.drawIndexedPrimitives(type:.triangle,indexCount:rig.indices.count,indexType:.uint16,
                                    indexBuffer:rig.index,indexBufferOffset:0)
        } else {
            e.setRenderPipelineState(display)
            e.drawPrimitives(type:.triangleStrip,vertexStart:0,vertexCount:4)
        }
    }

    func render(_ queue: MTLCommandQueue, _ pose: Pose, smile: Double = 0, animated: Bool = false, uncover: Stage.Guard? = nil) throws -> Pixels {
        let w = stage.canvas.width, h = stage.canvas.height
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.rgba8Unorm,width:w,height:h,mipmapped:false)
        d.usage = animated ? .renderTarget : .shaderWrite
        d.storageMode = .shared
        guard let command = queue.makeCommandBuffer(), let dst = queue.device.makeTexture(descriptor:d)
            else { throw Failure("readback") }
        let p = stage.bounded(pose)
        if animated {
            try require(rig != nil,"signed skin missing")
            try composite(command,p,p.smile)
            try draw(command,dst,p,audit:true)
        } else {
            try composite(command,p,max(smile,p.smile),uncover:uncover,readback:dst)
        }
        command.commit()
        command.waitUntilCompleted()
        try require(command.status == .completed,"GPU composition failed")
        var bytes = [UInt8](repeating:0,count:w*h*4)
        dst.getBytes(&bytes,bytesPerRow:w*4,from:MTLRegionMake2D(0,0,w,h),mipmapLevel:0)
        return Pixels(w:w,h:h,rgba:bytes)
    }
}
