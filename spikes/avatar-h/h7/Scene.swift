import CryptoKit
import Foundation
import Metal

struct BookScene: Codable {
  typealias Page = Painted.Page
  typealias Entry = Painted.Entry
  static let signer = "8746b6c50e78a980bd8bc6c5116a6c24ceedf6d95d88f5fd7d7973bb111d7b5a"
  static let overlay = "e9a94524339fdb45526b98e5d7609fd64cbf48e808cb56d40a92cfe9c3fec77c"
  static let parts = ["sleeveL", "sleeveR", "book", "armL", "armR", "handL", "handR"]
  let format, base, face: String
  let future: [String]
  let pages: [Page]
  let entries: [Entry]

  func validate(_ stage: Stage) throws {
    let keys = ["body0", "body1", "body2"] + ["A", "B"].flatMap { k in Self.parts.map { k + $0 } }
    try require(
      format == "h-stage-v2/H7A" && base == stage.sourceDigest && face == Self.overlay
        && future == ["pinch", "release", "rightArc"] && entries.map(\.key) == keys
        && pages.count == keys.count, "binding")
    for (i, p) in pages.enumerated() {
      let e = entries[i]
      try require(
        e.page == i && e.u == 2 && e.v == 2 && (5...512).contains(p.w) && (5...512).contains(p.h)
          && e.w == p.w - 4 && e.h == p.h - 4 && p.bytes.count == p.w * p.h * 4
          && (0...1152 - e.w).contains(e.x) && (940...1536 - e.h).contains(e.y), "scene bounds")
      if i < 3 { try require([e.x, e.y, e.w, e.h] == [384 * i, 1280, 384, 256], "torso") }
      var ink = false
      for y in 0..<p.h {
        for x in 0..<p.w {
          let j = (y * p.w + x) * 4
          let k = (min(p.h - 3, max(2, y)) * p.w + min(p.w - 3, max(2, x))) * 4
          if j == k {
            ink = ink || p.bytes[j + 3] > 0
          } else {
            for c in 0..<4 where p.bytes[j + c] != p.bytes[k + c] { throw Failure("gutter") }
          }
        }
      }
      try require(ink, "empty part")
    }
  }

  static func open(_ file: URL, _ pin: URL, _ stage: Stage) throws -> Self {
    let pub = try snapshot(pin, 65)
    try require(digest(pub) == signer, "scene issuer")
    let key = try P256.Signing.PublicKey(x963Representation: pub)
    let data = try snapshot(file, 8 * MiB)
    let sig = try P256.Signing.ECDSASignature(
      derRepresentation: snapshot(file.appendingPathExtension("sig"), 128))
    try require(key.isValidSignature(sig, for: data), "scene signature")
    let art = try PropertyListDecoder().decode(Self.self, from: data)
    try art.validate(stage)
    return art
  }
}

enum Reading: Int {
  case daily, open, hold
  var indices: [Int] {
    switch self {
    case .daily: return []
    case .open: return Array(0..<10)
    case .hold: return [0, 1, 2] + Array(10..<17)
    }
  }
}

struct Budget {
  static let spare = 30 * 16384
  static let target = 39 * MiB / 2
  static func admit(_ old: Int, _ next: Int, _ temporary: Int) throws {
    try require(
      (0...target).contains(old) && (0...target).contains(next) && (0...MiB).contains(temporary)
        && old + next + temporary <= target, "scene peak")
  }
  static func aligned(_ n: Int) -> Int { ((n + 16383) / 16384) * 16384 }
}

// All resources of a candidate are prepared on a serial worker. No shared heaps.
final class SetOfParts {
  let pose: Reading
  let textures: [MTLTexture]
  let boxes: [SIMD4<Int32>]
  let cost, peak: Int
  init(_ mode: Reading, _ scene: BookScene, _ gpu: MTLDevice, _ old: Int) throws {
    pose = mode
    let ids = mode.indices
    let desc = ids.map { i in
      let p = scene.pages[i]
      let d = MTLTextureDescriptor.texture2DDescriptor(
        pixelFormat: .rgba8Unorm, width: p.w, height: p.h, mipmapped: false)
      d.storageMode = .shared
      d.usage = .shaderRead
      return d
    }
    let sizes = desc.map { Budget.aligned(gpu.heapTextureSizeAndAlign(descriptor: $0).size) }
    let scratch = desc.map { Budget.aligned((($0.width * 4 + 255) / 256) * 256 * $0.height) }
    let total = sizes.reduce(0, +)
    let maxUpload = max(65536, scratch.max() ?? 0)
    try Budget.admit(old, total, maxUpload)
    var pages = [MTLTexture]()
    for (j, i) in ids.enumerated() {
      let p = scene.pages[i]
      guard let t = gpu.makeTexture(descriptor: desc[j]) else { throw Failure("texture") }
      try require(t.allocatedSize <= sizes[j], "texture reservation")
      // Direct upload into unified memory. Charge a padded page even
      // though replace needs no additional application-owned MTLBuffer.
      p.bytes.withUnsafeBytes {
        t.replace(
          region: MTLRegionMake2D(0, 0, p.w, p.h), mipmapLevel: 0, withBytes: $0.baseAddress!,
          bytesPerRow: p.w * 4)
      }
      pages.append(t)
    }
    textures = pages
    boxes = ids.map { i in
      let e = scene.entries[i]
      return SIMD4(Int32(e.x), Int32(e.y), Int32(e.w), Int32(e.h))
    }
    cost = total
    peak = old + total + maxUpload
  }
}
