import Foundation
import Metal

final class ReadingPass {
  let queue: MTLCommandQueue
  let display, audit: MTLRenderPipelineState
  let scene: BookScene
  let base: Int

  init(_ player: StageH6, _ source: BookScene) throws {
    queue = player.queue
    base = player.resident
    scene = source
    let gpu = player.queue.device
    let file = Bundle.main.executableURL!.deletingLastPathComponent().appendingPathComponent(
      "H7.metal")
    let lib = try gpu.makeLibrary(source: String(contentsOf: file, encoding: .utf8), options: nil)
    func pipeline(_ format: MTLPixelFormat) throws -> MTLRenderPipelineState {
      let d = MTLRenderPipelineDescriptor()
      d.vertexFunction = lib.makeFunction(name: "bookVertex")
      d.fragmentFunction = lib.makeFunction(name: "bookFragment")
      d.colorAttachments[0].pixelFormat = format
      return try gpu.makeRenderPipelineState(descriptor: d)
    }
    display = try pipeline(Renderer.format)
    audit = try pipeline(.rgba8Unorm)
  }

  func encode(
    _ cmd: MTLCommandBuffer, _ out: MTLTexture, _ parts: SetOfParts,
    _ shift: SIMD2<Float>, proof: Bool = false, foreground: Bool = false,
    warm: Bool = false
  ) throws {
    let pass = MTLRenderPassDescriptor()
    pass.colorAttachments[0].texture = out
    pass.colorAttachments[0].loadAction = warm ? .clear : .load
    pass.colorAttachments[0].storeAction = .store
    guard let draw = cmd.makeRenderCommandEncoder(descriptor: pass) else {
      throw Failure("book pass")
    }
    draw.setRenderPipelineState(proof ? audit : display)
    let y = out.height * 940 / 1536
    draw.setScissorRect(MTLScissorRect(x: 0, y: y, width: out.width, height: out.height - y))
    for (i, t) in parts.textures.enumerated() { draw.setFragmentTexture(t, index: i) }
    parts.boxes.withUnsafeBytes {
      draw.setFragmentBytes($0.baseAddress!, length: $0.count, index: 0)
    }
    var control = SIMD4<Float>(shift.x, shift.y, proof ? 1 : 0, foreground ? 1 : 0)
    draw.setFragmentBytes(&control, length: 16, index: 1)
    draw.drawPrimitives(type: .triangleStrip, vertexStart: 0, vertexCount: 4)
    draw.endEncoding()
  }

  func load(_ mode: Reading, old: Int) throws -> SetOfParts {
    try require(mode != .daily, "no daily pages")
    let p = try SetOfParts(mode, scene, queue.device, base + old + Budget.spare)
    try autoreleasepool {
      let d = MTLTextureDescriptor.texture2DDescriptor(
        pixelFormat: Renderer.format, width: 64, height: 64, mipmapped: false)
      d.usage = .renderTarget
      d.storageMode = .shared
      try require(queue.device.heapTextureSizeAndAlign(descriptor: d).size <= 65536, "warm reserve")
      guard let t = queue.device.makeTexture(descriptor: d), t.allocatedSize <= 65536,
        let cmd = queue.makeCommandBuffer()
      else { throw Failure("probe") }
      try encode(cmd, t, p, .zero, warm: true)
      cmd.commit()
      cmd.waitUntilCompleted()
      try require(cmd.status == .completed, "probe failed")
      var pixel: UInt32 = 0
      t.getBytes(&pixel, bytesPerRow: 4, from: MTLRegionMake2D(35, 49, 1, 1), mipmapLevel: 0)
      try require(pixel >> 24 > 200, "missing book")
    }
    return p
  }
}

// Only poll from the fenced display queue. Recheck intent after asynchronous
// completion. A stale job can never publish, even after A -> B -> A.
final class Loader {
  private let worker = DispatchQueue(
    label: "h7.upload", qos: .userInitiated, autoreleaseFrequency: .workItem)
  let pass: ReadingPass
  private let lock = NSLock()
  private var ready: Result<SetOfParts, Error>?
  private var token = 0, pending: Int?
  private var wanted = Reading.daily
  private(set) var current: SetOfParts?
  private var checks = [() -> Bool]()
  private(set) var peak: Int
  private(set) var refused = 0
  var mode: Reading { current?.pose ?? .daily }
  init(_ pass: ReadingPass) {
    self.pass = pass
    peak = pass.base + Budget.spare
  }
  private func retire(_ set: SetOfParts?) {
    for t in set?.textures ?? [] { checks.append({ [weak t] in t == nil }) }
  }
  func poll(_ next: Reading) {
    if wanted != next {
      wanted = next
      token += 1
    }
    if let job = pending {
      guard
        let result = lock.withLock({
          defer { ready = nil }
          return ready
        })
      else { return }
      pending = nil
      switch result {
      case .success(let set):
        peak = max(peak, set.peak)
        if job == token && wanted == set.pose {
          retire(current)
          current = set
        } else {
          retire(set)
        }
      case .failure: refused += 1
      }
      return
    }
    if wanted == mode || !checks.allSatisfy({ $0() }) { return }
    checks.removeAll()
    if wanted == .daily {
      retire(current)
      current = nil
      return
    }
    pending = token
    let old = current?.cost ?? 0
    worker.async { [self] in
      let result = Result { try autoreleasepool { try pass.load(next, old: old) } }
      lock.withLock { ready = result }
    }
  }
  func close() -> Bool {
    worker.sync {}
    if case .success(let set) = ready { retire(set) }
    ready = nil
    retire(current)
    current = nil
    return checks.allSatisfy { $0() }
  }
}
