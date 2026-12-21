import Foundation
import Metal

// A separate, non-presenting queue of work. Read back the same pass at
// native resolution, including an alpha-only view of the moving foreground.
func sample(
  _ player: StageH6, _ pass: ReadingPass, _ parts: SetOfParts?,
  _ input: Acting, _ width: Int = 1152, _ only: Bool = false
) throws -> Pixels {
  try autoreleasepool {
    let h = width * 4 / 3
    let d = MTLTextureDescriptor.texture2DDescriptor(
      pixelFormat: .rgba8Unorm, width: width, height: h, mipmapped: false)
    d.storageMode = .shared
    d.usage = .renderTarget
    let bytes = player.resident + (parts?.cost ?? 0)
    let reserve = Budget.aligned(pass.queue.device.heapTextureSizeAndAlign(descriptor: d).size)
    try require(bytes + reserve <= 24 * MiB, "readback cap")
    guard let t = pass.queue.device.makeTexture(descriptor: d), t.allocatedSize <= reserve,
      let cmd = pass.queue.makeCommandBuffer()
    else { throw Failure("audit") }
    try player.encode(cmd, t, input.pose, input.affect, audit: true)
    if let parts { try pass.encode(cmd, t, parts, input.offset, proof: true, foreground: only) }
    cmd.commit()
    cmd.waitUntilCompleted()
    try require(cmd.status == .completed, "audit GPU")
    var data = [UInt8](repeating: 0, count: width * h * 4)
    t.getBytes(&data, bytesPerRow: width * 4, from: MTLRegionMake2D(0, 0, width, h), mipmapLevel: 0)
    return Pixels(w: width, h: h, rgba: data)
  }
}

func auditBooks(_ player: StageH6, _ pass: ReadingPass, _ out: URL) throws {
  try FileManager.default.createDirectory(at: out, withIntermediateDirectories: false)
  func save(_ im: Pixels, _ name: String) throws {
    try im.encode().write(to: out.appendingPathComponent(name + ".png"))
  }
  print("device", pass.queue.device.name, "base", pass.base, "loading", player.loading)
  let idle = try player.sample(Pose(), Affect())
  try save(idle, "daily")
  let baseline = try sample(player, pass, nil, Acting(), 540)
  let hem = (719 * 540 + 225) * 4..<(719 * 540 + 320) * 4
  var act = Acting()
  let movie = FileManager.default.createFile(
    atPath: out.appendingPathComponent("clip.rgba").path, contents: nil)
  try require(movie, "movie")
  let file = try FileHandle(forWritingTo: out.appendingPathComponent("clip.rgba"))
  defer { try? file.close() }
  var gaps = "frame,breath,offsetY,lastY,clearRows,waistChanges\n"
  var weakPages = [() -> Bool]()
  for (segment, mode) in [Reading.daily, .open, .hold, .open, .daily].enumerated() {
    try require(weakPages.allSatisfy { $0() }, "unretired audit page")
    try autoreleasepool {
      let pages = mode == .daily ? nil : try pass.load(mode, old: 0)
      weakPages = (pages?.textures ?? []).map { t in { [weak t] in t == nil } }
      print("segment", segment, "resident", pass.base + (pages?.cost ?? 0))
      let still = try sample(player, pass, pages, Acting())
      try require(still.rgba.contains(255), "empty output")
      if segment == 1 || segment == 2 { try save(still, segment == 1 ? "A" : "B") }
      if segment == 4 {
        try save(still, "return")
        try require(still.rgba == idle.rgba, "neutral drift")
      }
      if segment == 1 {
        var test = Acting()
        for i in 0...361 {
          for _ in 0..<2 { test.step(.open, 1, nil, 0, 1 / 120) }
          if i >= 360 {
            let sign = i == 360 ? -1.0 : 1.0
            test.pose.breath = sign
            test.pose.shoulders = sign
            test.offset = Acting.shift(sign, -sign, sign)
          }
          let fg = try sample(player, pass, pages, test, 1152, true)
          let full = try sample(player, pass, pages, test)
          var last = 0
          var delta = 0
          for y in 1280..<1536 {
            for x in 550..<613 where fg.rgba[(1152 * y + x) * 4 + 3] >= 128 { last = y }
            if y >= 1364 {
              for x in 480..<686 {
                let j = (1152 * y + x) * 4
                if full.rgba[j..<(j + 4)] != idle.rgba[j..<(j + 4)] { delta += 1 }
              }
            }
          }
          gaps += "\(i),\(test.pose.breath),\(test.offset.y),\(last),\(1363-last),\(delta)\n"
          try require(
            (1330...1362).contains(last) && delta == 0,
            "contact or waist drift \(i) \(last) \(delta)")
        }
        try gaps.write(
          to: out.appendingPathComponent("clearance.csv"), atomically: true, encoding: .utf8)
      }
      if segment == 2 {
        var faces = Set<String>()
        var mouths = Set<String>()
        for i in 1...12 {
          var pose = Acting()
          for _ in 0..<80 { pose.step(.hold, i, nil, 0, 1 / 120) }
          pose.pose = Pose()
          pose.offset = .zero
          let shot = try sample(player, pass, pages, pose)
          faces.insert(digest(Data(shot.crop([398, 480, 390, 256]).rgba)))
          try save(shot, "E" + String(i))
        }
        for i in 0..<9 {
          var pose = Acting()
          for _ in 0..<80 { pose.step(.hold, 5, i, 1, 1 / 120) }
          pose.pose = Pose(mouth: 1)
          let shot = try sample(player, pass, pages, pose)
          mouths.insert(digest(Data(shot.crop([530, 677, 115, 55]).rgba)))
          try save(shot, "speech" + String(i))
          for _ in 0..<36 {
            let before = pose.energy
            pose.step(.hold, 5, nil, 0, 1 / 120)
            try require(pose.energy <= before, "energy")
          }
          try require(pose.energy == 0, "release")
        }
        print("unique", faces.count, mouths.count)
        try require(faces.count == 12 && mouths.count == 9, "facial slots")
      }
      for frame in 0..<[90, 270, 300, 120, 60][segment] {
        let slot = segment == 2 && (55..<217).contains(frame) ? (frame - 55) / 18 : nil
        for _ in 0..<2 {
          act.step(
            mode, [5, 2, 8, 9][min(3, frame / 75)], slot,
            slot == nil ? 0 : 0.82 + 0.17 * sin(Double(frame) * 0.26), 1 / 120)
        }
        let shot = try sample(player, pass, pages, act, 540)
        try require(shot.rgba[hem] == baseline.rgba[hem], "scaled hem changed")
        for j in stride(from: 3, to: 540 * 16 * 4, by: 4) {
          try require(shot.rgba[j] == 0, "opaque canvas edge")
        }
        try file.write(contentsOf: Data(shot.rgba))
      }
    }
  }
  print("return E01 identical, 840 frames")
}
