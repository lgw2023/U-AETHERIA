import Foundation
import Metal
import CryptoKit

struct Atlas: Decodable {
  let version, source, underpaint: String
  let names: [String]
  let rects: [[Int]]
  let table, colors: Data

  static func read(_ url: URL, _ key: URL, _ turn: URL) throws -> Data {
    let pub = try snapshot(key,65)
    let bytes = try snapshot(url,8*MiB)
    let sig = try P256.Signing.ECDSASignature(derRepresentation:
      snapshot(url.appendingPathExtension("sig"),128))
    try require(digest(pub) == "7ebb8f22b3281abf04f74ef1afbc4c6705c5dbfe95232bddda545009ff71b1be" &&
      digest(bytes) == "749f1159c37263a4f8954600b90e4c651eb654cf16acd681890f3f895628173f",
      "R3 issuer or revision")
    let verifier = try P256.Signing.PublicKey(x963Representation:pub)
    try require(verifier.isValidSignature(sig,for:bytes), "R3 signature")
    let dependency = try snapshot(turn,5*MiB)
    try require(digest(dependency) == "5dc892587b62991f5f0488559e59f2213f1d0da107eb1d7fd45620b3f0fbf4cc","H6D revision")
    return try JSONDecoder().decode(Self.self,from:bytes).pack()
  }

  func pack() throws -> Data {
    try require(version == "H8A.2-R3" &&
      source == "134f682aed641e240b9df869665ac70e3c4d7310e663cf714f099c75a7447fa6" &&
      underpaint == "b921cb12f65511a1ccf2f0b4825f8905c34b4ebf6a41fc5d3bd511e40fe64b55" &&
      names.joined(separator:" ") == "tail.R tail.L shin.R shin.L boot.R boot.L strap.R shorts panel.R panel.L mantle chest sleeve.R sleeve.L" &&
      rects.count == names.count && colors.count <= 5120*1024 && table.count <= 131072,
      "invalid atlas")
    // One int4 rectangle, then eleven (offset,width,height,columns) records per part.
    var header = [SIMD4<Int32>]()
    var index = 0, count = 0
    for r in rects {
      try require(r.count == 4 && r.allSatisfy { (0...2080).contains($0) } &&
        r[0]+r[2] <= 800 && r[1] >= 391 && r[1]+r[3] <= 2080 && min(r[2],r[3])>0,
        "bad crop")
      header.append(SIMD4(r.map(Int32.init)))
      var w = r[2], h = r[3], last = -1
      for _ in 0..<11 {
        if last >= 0 { header.append(header[last]); continue }
        header.append(SIMD4(Int32(index),Int32(w),Int32(h),Int32((w+15)/16)))
        if w == 1 && h == 1 { last = header.count-1 }
        let end = index + ((w+15)/16)*((h+15)/16)
        try require(end*2 <= table.count,"short map")
        let prior = count
        while index < end {
          let id = Int(table[2*index])+256*Int(table[2*index+1])
          if id != 0 {
            count += 1
            try require(id == count,"tile order")
          }
          index += 1
        }
        try require(prior != count,"empty mip")
        w = max(w/2,1); h = max(h/2,1)
      }
      try require(last >= 0,"incomplete chain")
    }
    try require(index*2 == table.count && count*1024 == colors.count,"atlas length")
    var bytes = header.withUnsafeBytes { Data($0) }
    bytes.append(table)
    try require(bytes.count <= 32768,"metadata")
    bytes.count = 32768
    bytes.append(colors)
    return bytes
  }
}

struct Drape {
  var offset = SIMD2<Double>.zero, speed = SIMD2<Double>.zero
  var drift = 0.0, breath = 0.0
  mutating func step(_ a: Acting, _ head: Head, reduced: Bool) {
    if reduced { self = Drape(); return }
    drift = 1.25*sin(a.elapsed*0.86) + head.yaw*0.055
    breath = a.pose.breath
    let goal = SIMD2(1.35*drift - 2*breath, 1.2*drift + 2*breath)
    speed += ((goal-offset)*SIMD2(32,28) - speed*7.5)/120
    offset += speed/120
  }
}

final class Wardrobe {
  static let steady = 1753*MiB/100, peak = 1778*MiB/100, window = MiB/4
  private let source: Data
  private let player: StageH6
  private let pipeline: MTLRenderPipelineState
  private let sampler: MTLSamplerState
  private var target: MTLTexture?
  private var tiles: MTLBuffer?
  private weak var oldTarget: MTLTexture?
  private weak var oldTiles: MTLBuffer?
  private weak var transfer: MTLBuffer?
  private(set) var high = 0, live = 0, generation = 0
  private(set) var drains = 0
  var ready: Bool { target != nil }
  var full: Bool { tiles != nil }
  var drape = Drape()
  var base: Int { player.combined + 16384 } // three frames of draw constants
  var retired: Bool { oldTarget == nil && oldTiles == nil && transfer == nil }
  init(_ renderer: StageH6, _ bytes: Data) throws {
    source = bytes
    player = renderer
    let gpu = renderer.queue.device
    let folder = Bundle.main.resourceURL ?? Bundle.main.executableURL!.deletingLastPathComponent()
    let shader = try String(contentsOf:folder.appendingPathComponent("Body.metal"),encoding:.utf8)
    let lib = try gpu.makeLibrary(source:shader,options:nil)
    let d = MTLRenderPipelineDescriptor()
    d.vertexFunction = lib.makeFunction(name:"tileVertex")
    d.fragmentFunction = lib.makeFunction(name:"tileFragment")
    let c = d.colorAttachments[0]!
    c.pixelFormat = Renderer.format
    c.isBlendingEnabled = true
    c.sourceRGBBlendFactor = .one
    c.sourceAlphaBlendFactor = .one
    c.destinationRGBBlendFactor = .oneMinusSourceAlpha
    c.destinationAlphaBlendFactor = .oneMinusSourceAlpha
    pipeline = try gpu.makeRenderPipelineState(descriptor:d)
    let s = MTLSamplerDescriptor()
    s.maxAnisotropy = 4
    s.minFilter = .linear; s.magFilter = .linear; s.mipFilter = .linear
    s.sAddressMode = .clampToZero; s.tAddressMode = .clampToZero
    guard let state = gpu.makeSamplerState(descriptor:s) else { throw Failure("sampler") }
    sampler = state
    high = Budget.aligned(renderer.loading)
    _ = try select(true,fenced:true)
  }

  func release() -> Bool {
    if target != nil {
      oldTarget = target; oldTiles = tiles
      target = nil; tiles = nil
      live = base
    }
    return retired
  }
  // Serial render queue only. A busy GPU keeps the current generation visible.
  @discardableResult func select(_ next: Bool, fenced: Bool) throws -> Bool {
    if target != nil && full == next { return true }
    if !fenced { return false }
    let gpu = player.queue.device
    let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:Renderer.format,
      width:next ? 480 : 768,height:next ? 576 : 1024,mipmapped:true)
    d.storageMode = .private; d.usage = [.shaderRead,.renderTarget]
    let head = Budget.aligned(gpu.heapTextureSizeAndAlign(descriptor:d).size)
    func size(_ n: Int) -> Int {
      Budget.aligned(gpu.heapBufferSizeAndAlign(length:n,options:.storageModeShared).size)
    }
    let atlas = next ? size(source.count) : 0
    let reserve = next ? size(Self.window) : 0
    let cost = base + head + atlas
    try require(cost <= Self.steady && cost+reserve <= Self.peak && high <= Self.peak,
                "budget base=\(base) head=\(head) atlas=\(atlas) peak=\(cost+reserve)")
    let had = ready
    guard release() else { return false }
    if had { drains += 1 }
    do {
      try autoreleasepool {
        guard let t = gpu.makeTexture(descriptor:d), t.allocatedSize <= head else {
          throw Failure("head allocation")
        }
        target = t
        if next {
          guard let dst = gpu.makeBuffer(length:source.count,options:.storageModeShared),
                dst.allocatedSize <= atlas,
                let stage = gpu.makeBuffer(length:Self.window,options:.storageModeShared),
                stage.allocatedSize <= reserve else { throw Failure("body allocation") }
          transfer = stage
          source.withUnsafeBytes { data in
            for i in stride(from:0,to:data.count,by:Self.window) {
              let n = min(Self.window,data.count-i)
              stage.contents().copyMemory(from:data.baseAddress!.advanced(by:i),byteCount:n)
              dst.contents().advanced(by:i).copyMemory(from:stage.contents(),byteCount:n)
            }
          }
          tiles = dst
        }
      }
      try require(retired,"staging retained")
    } catch {
      _ = release()
      if next && retired { _ = try select(false,fenced:true) }
      throw error
    }
    live = cost; high = max(high,cost+reserve)
    generation += 1
    return true
  }

  func encode(_ cmd: MTLCommandBuffer, _ out: MTLTexture, _ pose: Pose, _ face: Affect) throws {
    guard let t = target else { throw Failure("draining") }
    try player.encode(cmd,t,pose,face,audit:false)
    guard let mip = cmd.makeBlitCommandEncoder() else { throw Failure("mips") }
    mip.generateMipmaps(for:t)
    mip.endEncoding()
    let pass = MTLRenderPassDescriptor()
    pass.colorAttachments[0].texture = out
    pass.colorAttachments[0].loadAction = .clear
    pass.colorAttachments[0].clearColor = MTLClearColorMake(0,0,0,0)
    pass.colorAttachments[0].storeAction = .store
    guard let draw = cmd.makeRenderCommandEncoder(descriptor:pass) else { throw Failure("stage") }
    draw.setRenderPipelineState(pipeline)
    let scale = min(Float(out.width)/(full ? 800:576),Float(out.height)/(full ? 2080:768))
    let uniforms = [SIMD4(Float(out.width),Float(out.height),scale,full ? 1:0),
      SIMD4(Float(drape.drift),Float(drape.breath),Float(drape.offset.x),Float(drape.offset.y))]
    uniforms.withUnsafeBytes {
      draw.setVertexBytes($0.baseAddress!,length:$0.count,index:0)
      draw.setFragmentBytes($0.baseAddress!,length:$0.count,index:0)
    }
    if let tiles {
      draw.setVertexBuffer(tiles,offset:0,index:1)
      draw.setFragmentBuffer(tiles,offset:0,index:1)
    } else {
      var dummy = SIMD4<Int32>.zero
      draw.setVertexBytes(&dummy,length:16,index:1)
      draw.setFragmentBytes(&dummy,length:16,index:1)
    }
    draw.setFragmentTexture(t,index:0)
    draw.setFragmentSamplerState(sampler,index:0)
    draw.drawPrimitives(type:.triangleStrip,vertexStart:0,vertexCount:4,instanceCount:full ? 15:1)
    draw.endEncoding()
  }
}
