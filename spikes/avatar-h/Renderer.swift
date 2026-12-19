import AppKit
import Metal

struct Failure: Error, CustomStringConvertible {
    let description: String
    init(_ message: String) { description = message }
}

func require(_ condition: Bool, _ message: String) throws {
    if !condition { throw Failure(message) }
}

final class Renderer {
    #if SIGNED_STAGE
    var signedStage: StageRenderer?
    #endif
    let device: MTLDevice
    let pipeline: MTLRenderPipelineState
    let queue: MTLCommandQueue
    static let format = MTLPixelFormat.bgra8Unorm_srgb

    init() throws {
        guard let gpu = MTLCreateSystemDefaultDevice(), let commands = gpu.makeCommandQueue(),
              let executable = Bundle.main.executableURL else { throw Failure("Metal device unavailable") }
        device = gpu
        queue = commands
        let file = executable.deletingLastPathComponent().appendingPathComponent("Preview.metal")
        let library = try gpu.makeLibrary(source: String(contentsOf: file, encoding: .utf8), options: nil)
        let desc = MTLRenderPipelineDescriptor()
        desc.vertexFunction = library.makeFunction(name: "stageVertex")
        desc.fragmentFunction = library.makeFunction(name: "avatar")
        let color = desc.colorAttachments[0]!
        color.pixelFormat = Self.format
        color.isBlendingEnabled = true
        color.sourceRGBBlendFactor = .one
        color.sourceAlphaBlendFactor = .one
        color.destinationRGBBlendFactor = .oneMinusSourceAlpha
        color.destinationAlphaBlendFactor = .oneMinusSourceAlpha
        pipeline = try gpu.makeRenderPipelineState(descriptor: desc)
    }

    func encode(_ pose: Pose, into texture: MTLTexture, layers: Range<Int> = 0..<8) throws -> MTLCommandBuffer {
        #if SIGNED_STAGE
        if let stage = signedStage {
            guard let command = queue.makeCommandBuffer() else { throw Failure("command buffer") }
            try stage.present(command,texture,pose)
            return command
        }
        #endif
        let pass = MTLRenderPassDescriptor()
        let target = pass.colorAttachments[0]!
        target.texture = texture
        target.loadAction = .clear
        target.clearColor = MTLClearColorMake(0,0,0,0)
        target.storeAction = .store
        guard let command = queue.makeCommandBuffer(),
              let encoder = command.makeRenderCommandEncoder(descriptor: pass) else {
            throw Failure("Metal encoding failed")
        }
        encoder.setRenderPipelineState(pipeline)
        pose.uniforms.withUnsafeBytes { encoder.setFragmentBytes($0.baseAddress!, length: $0.count, index: 0) }
        encoder.drawPrimitives(type: .triangleStrip, vertexStart: 0, vertexCount: 4,
                               instanceCount: layers.count, baseInstance: layers.lowerBound)
        encoder.endEncoding()
        return command
    }

    // Read only this process's own offscreen texture. No desktop capture.
    func pixels(_ pose: Pose, layers: Range<Int> = 0..<8, scale: Int = 1) throws -> [UInt8] {
        let w = 300 * scale, h = 400 * scale
        let desc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: Self.format, width: w,
                                                           height: h, mipmapped: false)
        desc.storageMode = .shared
        desc.usage = .renderTarget
        guard let tex = device.makeTexture(descriptor: desc) else { throw Failure("test texture") }
        let command = try encode(pose, into: tex, layers: layers)
        command.commit()
        command.waitUntilCompleted()
        try require(command.status == .completed, "GPU test failed")
        var data = [UInt8](repeating: 0, count: w*h*4)
        tex.getBytes(&data, bytesPerRow: w*4, from: MTLRegionMake2D(0,0,w,h), mipmapLevel: 0)
        return data
    }
}
