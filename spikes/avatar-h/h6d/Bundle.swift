import Foundation
import CryptoKit
import Metal

struct TurnArt: Decodable {
  static let pin = "7349cde13bbd947b2caa352f583f01775ca62a55f9cebc8fdee7b96ad6146da8"
  let version, base, face, book, board: String
  let gain: Double
  let layers: [String]
  let mesh, table, colors: Data
  static func read(_ url: URL, _ pinURL: URL, _ bookURL: URL) throws -> Self {
    let key = try snapshot(pinURL,65)
    try require(digest(key) == pin, "turn issuer")
    let verifier = try P256.Signing.PublicKey(x963Representation: key)
    let bytes = try snapshot(url,5*MiB)
    let sig = try P256.Signing.ECDSASignature(derRepresentation:
      snapshot(url.appendingPathExtension("sig"),128))
    try require(verifier.isValidSignature(sig, for: bytes), "turn signature")
    let art = try JSONDecoder().decode(Self.self,from:bytes)
    try art.validate()
    let book = try snapshot(bookURL,8*MiB)
    try require(art.book == digest(book),"book revision")
    return art
  }
  func validate() throws {
    try require(version == "H6D.1" && face == BookScene.overlay &&
      board == "9c88374be3ba366f2b6c56eb0b7b5a8f10b0553f57b797e9553d898ea1210219" &&
      base == "c06bbfbdd041b3f1870350c4d00720ce5af85fd9604d5b6ad9492d56f01f552c" &&
      abs(gain-0.609748635)<1e-7 &&
      layers == ["mantle","neck","lower","left","right","tag","near","far","behind","strand"] &&
      mesh.count == 145*109*8 && table.count == 10*72*54*2 &&
      colors.count <= 3008*1024, "turn binding")
    var n = 0
    for j in layers.indices {
      let start = n
      for i in j*3888..<(j+1)*3888 {
        let id = Int(table[2*i])+256*Int(table[2*i+1])
        if id == 0 { continue }
        n += 1
        try require(n == id, "turn table")
      }
      try require(n > start && (j != 0 || n <= 42),"turn material")
    }
    try require(n*1024 == colors.count, "turn length")
    try mesh.withUnsafeBytes { raw in
      for (i,v) in raw.bindMemory(to:Int16.self).enumerated() {
        let k = i % 4
        let range = k == 3 ? 0...128 : k == 2 ? 0...25600 : -8192...8192
        try require(range.contains(Int(v)),"turn vertex")
      }
    }
  }
}

final class TurnPass {
  private(set) var buffers = [MTLBuffer]()
  private var retired = [() -> Bool]()
  private let streams: [Data], caps: [Int], device: MTLDevice
  private(set) var uploads = 0
  private var idle = 0
  var loaded: Bool { buffers.count == 3 }
  let display, proof: MTLRenderPipelineState
  let cost: Int
  let gain: Float
  static let uniforms = 16384 // setBytes snapshots, at most three drawables
  init(_ stage: StageH6, _ art: TurnArt) throws {
    let gpu = stage.queue.device
    gain = Float(art.gain)
    let folder = Bundle.main.resourceURL ?? Bundle.main.executableURL!.deletingLastPathComponent()
    #if NATIVE_LIBRARIES
    let lib = try nativeLibrary(gpu,folder.appendingPathComponent("Turn.metal"))
    #else
    let source = try String(contentsOf:folder.appendingPathComponent("Turn.metal"),encoding:.utf8)
    let lib = try gpu.makeLibrary(source:source,options:nil)
    #endif
    func pipeline(_ format: MTLPixelFormat) throws -> MTLRenderPipelineState {
      let desc = MTLRenderPipelineDescriptor()
      desc.vertexFunction = lib.makeFunction(name:"turnVertex")
      desc.fragmentFunction = lib.makeFunction(name:"turnFragment")
      desc.colorAttachments[0].pixelFormat = format
      return try gpu.makeRenderPipelineState(descriptor:desc)
    }
    display = try pipeline(Renderer.format)
    proof = try pipeline(.rgba8Unorm)
    device = gpu
    #if NATIVE_SCENES
    streams = [art.mesh, art.table, coldStorage(art.colors)]
    #else
    streams = [art.mesh, art.table, art.colors]
    #endif
    caps = streams.map { Budget.aligned(gpu.heapBufferSizeAndAlign(
      length:$0.count,options:.storageModeShared).size) }
    let total = caps.reduce(Self.uniforms,+)
    try require(total <= 15*MiB/4 && stage.resident+total <= 31*MiB/2 &&
      total+16*MiB+MiB/4 <= Budget.target,"turn preflight")
    cost = total
    try upload()
  }
  private func upload() throws {
    let gpu = device
    buffers = try zip(streams,caps).map { data, cap in
      guard let b = gpu.makeBuffer(length:data.count,options:.storageModeShared),
        b.allocatedSize <= cap else { throw Failure("turn allocation") }
      data.withUnsafeBytes { bytes in
        for i in stride(from:0,to:data.count,by:256*1024) {
          b.contents().advanced(by:i).copyMemory(from:bytes.baseAddress!.advanced(by:i),
            byteCount:min(256*1024,data.count-i))
        }
      }
      return b
    }
    uploads += 1
  }
  // Called only between display submissions. Never evict at a crossing.
  // The book loader owns the same transfer window while it has a job.
  func request(_ active: Bool, fenced: Bool, transferFree: Bool) throws {
    idle = active ? 0 : min(idle+1,120)
    guard fenced && transferFree else { return }
    if idle == 120 && loaded {
      retired = buffers.map { b in { [weak b] in b == nil } }
      buffers.removeAll()
    } else if active && !loaded && retired.allSatisfy({ $0() }) {
      retired.removeAll()
      try upload()
    }
  }
  func bind(_ draw: MTLRenderCommandEncoder, _ state: Head, audit: Bool) {
    draw.setRenderPipelineState(audit ? proof : display)
    let params = [SIMD4(Float(state.yaw),Float(state.pitch),Float(state.swing),Float(state.lag)),
                  SIMD4(gain,audit ? 1 : 0,0,0)]
    draw.setVertexBuffer(buffers[0],offset:0,index:3)
    draw.setFragmentBuffer(buffers[1],offset:0,index:0)
    draw.setFragmentBuffer(buffers[2],offset:0,index:1)
    params.withUnsafeBytes {
      draw.setVertexBytes($0.baseAddress!,length:$0.count,index:4)
      draw.setFragmentBytes($0.baseAddress!,length:$0.count,index:2)
    }
  }
}
