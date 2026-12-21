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
    try player.encode(cmd, t, input.pose, input.affect, audit: true) { draw in
      if let parts { pass.append(draw, t, parts, input.cue, proof: true, foreground: only) }
    }
    cmd.commit()
    cmd.waitUntilCompleted()
    try require(cmd.status == .completed, "audit GPU")
    var data = [UInt8](repeating: 0, count: width * h * 4)
    t.getBytes(&data, bytesPerRow: width * 4, from: MTLRegionMake2D(0, 0, width, h), mipmapLevel: 0)
    return Pixels(w: width, h: h, rgba: data)
  }
}

func auditBooks(_ player: StageH6, _ pass: ReadingPass, _ out: URL, movie: Bool = false) throws {
  try FileManager.default.createDirectory(at: out, withIntermediateDirectories: false)
  func save(_ im: Pixels, _ name: String) throws {
    try im.encode().write(to: out.appendingPathComponent(name + ".png"))
  }
  let idle = try player.sample(Pose(), Affect())
  try save(idle, "daily")
  print("device", player.queue.device.name, pass.base, player.loading)
  weak var first: MTLBuffer?
  try autoreleasepool {
    let pages = try pass.load(.open, old: 0)
    first = pages.textures[0]
    print("resident", pass.base + pages.cost, "peak", pages.peak)
    var actor = Acting()
    for (i, clock) in [
      0.0, 0.65, 1.0, 1.25, 1.6, 2.16, 2.85, 3.7, 4.6, 5.14, 5.48, 5.75, 6.35, 6.9, 7.1, 7.42, 8.1,
    ].enumerated() {
      actor.cue = Cue(leaf: Float(clock))
      try save(sample(player, pass, pages, actor), "turn" + String(i))
    }
    for i in 0...12 {
      actor.cue = Cue(fold: Float(i) / 12)
      try save(sample(player, pass, pages, actor), "fold" + String(i))
    }
    for i in 1...5 {
      actor.cue = Cue(lift: Float(i) / 6)
      try save(sample(player, pass, pages, actor), "lift" + String(i))
    }
    if !movie { return }
    try movieAudit(player, pass, pages, out, idle)
  }
  try require(first == nil, "atlas still live")
  let back = try player.sample(Pose(), Affect())
  try save(back, "return")
  try require(idle.rgba == back.rgba, "E01")
  print("E01 identical")
}

func movieAudit(
  _ player: StageH6, _ pass: ReadingPass, _ pages: SetOfParts, _ out: URL, _ idle: Pixels
) throws {
  let path = out.appendingPathComponent("movie.rgba")
  try require(FileManager.default.createFile(atPath: path.path, contents: nil), "clip")
  let file = try FileHandle(forWritingTo: path)
  defer { try? file.close() }
  var actor = Acting()
  let baseline = try sample(player, pass, nil, actor, 540)
  let belt = (719 * 540 + 225) * 4..<(719 * 540 + 320) * 4
  var rows =
    "frame,page,line,point,remaining,action,serial,turn,fold,commits,recalls,restores,emotion,phoneme,energy\n"
  for f in 0..<(Program.length / 2) {
    for i in 0..<2 {
      Program.demo(2 * f + i, &actor.reader)
      actor.step()
    }
    let r = actor.reader
    let image = try sample(player, pass, r.entry == 0 ? nil : pages, actor, 540)
    if image.rgba[belt] != baseline.rgba[belt] {
      // At entry/exit the book passes in front of the fixed belt.
      let fg = try sample(player, pass, pages, actor, 540, true)
      for j in stride(from: belt.lowerBound, to: belt.upperBound, by: 4) where fg.rgba[j + 3] == 0 {
        try require(
          image.rgba[j..<(j + 4)] == baseline.rgba[j..<(j + 4)], "visible hem at " + String(f))
      }
    }
    try require(image.rgba[(270 + 540 * 265) * 4 + 3] > 220, "blank")
    rows +=
      "\(f),\(r.cursor.page),\(r.cursor.line+1),\(r.cursor.point),\(r.cursor.remaining),\(r.action),\(r.serial),\(r.turn),\(r.fold),\(r.committed),\(r.reversals),\(r.restores),\(actor.affect.plate),\(actor.affect.phoneme),\(actor.energy)\n"
    try file.write(contentsOf: Data(image.rgba))
  }
  let r = actor.reader
  try require(r.committed == 1 && r.reversals == 1 && r.restores == 1 && r.markErrors == 0, "demo")
  try rows.write(to: out.appendingPathComponent("score.csv"), atomically: true, encoding: .utf8)
  print("demo", r.committed, r.reversals, r.restores, r.markErrors)
}
