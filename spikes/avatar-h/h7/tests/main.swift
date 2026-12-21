import Foundation
import Metal

// Run separately so negative fixtures cannot be selected from the preview.
func refused(_ name: String, _ body: () throws -> Void) throws {
  do { try body() } catch {
    print("rejected", name)
    return
  }
  throw Failure("unexpected acceptance: " + name)
}

func run() throws {
  runReaderChecks()
  let args = CommandLine.arguments
  try require(args.count == 7, "six package and pin paths")
  func url(_ i: Int) -> URL { URL(fileURLWithPath: args[i]) }
  let (player, scene) = try autoreleasepool { () throws -> (StageH6, BookScene) in
    let package = try verifiedH01(url(1), url(2))
    let face = try Painted.load(args[3], args[4], package.stage)
    let scene = try BookScene.open(url(5), url(6), package.stage)
    return (try StageH6(package, face), scene)
  }
  let pass = try ReadingPass(player, scene)
  let before = try player.sample(Pose(), Affect())
  try refused("wrong issuer") { _ = try BookScene.open(url(5), url(4), player.stage) }
  try refused("other signed artifact") { _ = try BookScene.open(url(3), url(6), player.stage) }
  try Budget.admit(Budget.target - 2, 1, 1)
  try refused("one byte over") { try Budget.admit(Budget.target - 2, 1, 2) }
  try refused("overflow") { try Budget.admit(Int.max, Int.max, Int.max) }
  for i in scene.layers.indices {
    var missing = scene.layers
    missing.remove(at: i)
    let partial = BookScene(
      format: scene.format, base: scene.base, face: scene.face, layers: missing,
      table: scene.table, data: scene.data)
    try refused("missing layer \(i)") { try partial.validate(player.stage) }
  }
  for size in [1, 1024] {
    let broken = BookScene(
      format: scene.format, base: scene.base, face: scene.face, layers: scene.layers,
      table: scene.table, data: scene.data.dropLast(size))
    try refused("truncated payload") { try broken.validate(player.stage) }
  }
  try refused("preflight") { _ = try pass.load(.hold, old: Budget.target - pass.base) }
  let loader = Loader(pass)
  // Even if the GPU has already finished, cancellation precedes the
  // render queue's next chance to promote the upload.
  for _ in 0..<20 {
    loader.poll(.open)
    loader.poll(.daily)
    try require(loader.mode == .daily, "cancellation")
  }
  func settle(_ next: Reading) throws {
    let until = Date().addingTimeInterval(3)
    repeat {
      loader.poll(next)
      if loader.mode == (next == .daily ? .daily : .open) { return }
      usleep(1000)
    } while Date() < until
    throw Failure("upload timeout")
  }
  try settle(.open)
  loader.poll(.hold)
  loader.poll(.open)
  for _ in 0..<30 {
    loader.poll(.open)
    try require(loader.mode == .open, "superseded B")
    usleep(1000)
  }
  try settle(.hold)
  try settle(.daily)
  // Compare every published surface to a known, non-empty frame using
  // actual Metal readbacks. Keep CPU digests only between swaps.
  let cycle: [Reading] = [.open, .pinch, .released, .open, .hold, .daily]
  var hashes = [Reading: String]()
  for i in 0..<72 {
    try autoreleasepool {
      let next = cycle[i % cycle.count]
      try settle(next)
      var actor = Acting()
      if next == .hold { actor.cue.fold = 1 }
      if next == .pinch { actor.cue.leaf = 2.2 }
      if next == .released { actor.cue.leaf = 6.35 }
      let image = try sample(player, pass, loader.current, actor, 360)
      let bytes = Data(image.rgba)
      let hash = digest(bytes)
      try require(image.rgba[(180 + 360 * 185) * 4 + 3] > 245 && bytes.contains(255), "blank")
      try require(hashes[next] == nil || hashes[next] == hash, "incorrect switch frame")
      hashes[next] = hash
    }
  }
  try require(Set(hashes.values).count == 5, "indistinguishable states")
  print("72 Metal readbacks, five exact identities")
  try require(
    loader.close() && loader.refused == 0 && loader.peak <= Budget.target, "resource fence")
  let after = try player.sample(Pose(), Affect())
  try require(before.rgba == after.rgba, "daily")
  print("cancel, stale, reuse, release and rollback OK")
}

do { try run() } catch {
  print(error)
  exit(1)
}
