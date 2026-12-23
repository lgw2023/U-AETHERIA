import CryptoKit
import Foundation
import Metal

struct BookScene: Codable {
  static let signer = "8746b6c50e78a980bd8bc6c5116a6c24ceedf6d95d88f5fd7d7973bb111d7b5a"
  static let overlay = "e9a94524339fdb45526b98e5d7609fd64cbf48e808cb56d40a92cfe9c3fec77c"
  static let names = [
    "torso", "open", "support", "rest", "pinch", "corner",
    "release", "leaf", "closed", "fold", "palm", "exposed", "hinge", "back",
  ]
  let format, base, face: String
  let layers: [String]
  let table, data: Data

  func validate(_ stage: Stage) throws {
    let stride = 41 * 72
    try require(
      format == "h-stage-v2/H7B.1" && base == stage.sourceDigest && face == Self.overlay
        && layers == Self.names && table.count == layers.count * stride * 2
        && data.count % 1024 == 0 && data.count <= 5 * MiB, "scene binding")
    var used = 0
    for j in layers.indices {
      let old = used
      for i in (j * stride)..<((j + 1) * stride) {
        let block = Int(table[2 * i]) + Int(table[2 * i + 1]) * 256
        if block == 0 { continue }
        used += 1
        try require(block == used, "aliased or missing block")
      }
      try require(used > old, "empty layer")
    }
    try require(used * 1024 == data.count, "short atlas")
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

struct Budget {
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
  let textures: [MTLBuffer]
  let cost, peak: Int
  init(_ mode: Reading, _ scene: BookScene, _ gpu: MTLDevice, _ old: Int) throws {
    pose = mode
    let streams = [scene.table, scene.data]
    let sizes = streams.map {
      Budget.aligned(
        gpu.heapBufferSizeAndAlign(
          length: $0.count, options: .storageModeShared
        ).size)
    }
    cost = sizes.reduce(0, +)
    // Direct unified-memory writes, one 256 KiB upload window including warmup.
    let scratch = 256 * 1024
    try Budget.admit(old, cost, scratch)
    try require(old + cost <= 16 * MiB, "resident budget")
    peak = old + cost + scratch
    textures = try zip(streams, sizes).map { bytes, reservation in
      guard let page = gpu.makeBuffer(length: bytes.count, options: .storageModeShared),
        page.allocatedSize <= reservation
      else { throw Failure("folio allocation") }
      bytes.withUnsafeBytes { src in
        for offset in stride(from: 0, to: bytes.count, by: scratch) {
          page.contents().advanced(by: offset).copyMemory(
            from: src.baseAddress!.advanced(by: offset),
            byteCount: min(scratch, bytes.count - offset))
        }
      }
      return page
    }
  }
}
