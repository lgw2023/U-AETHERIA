import AppKit
import Metal

var args = CommandLine.arguments
do {
  if args.count == 1 || args.last == "--audit-demo" || args[1].hasPrefix("-psn_") {
    guard let folder = Bundle.main.resourceURL else { throw Failure("resources") }
    args = [args[0]] + (0..<6).flatMap { n in
      ["bundle","pin"].map { folder.appendingPathComponent("\($0)/\(n)").path }
    }
  }
  try require(args.count >= 13,"H7C requires six package/key pairs")
  func url(_ i: Int) -> URL { URL(fileURLWithPath:args[i]) }
  let option = args.count > 13 ? args[13] : ""
  let data = try Atlas.read(url(9),url(10),url(7))
  let player = try autoreleasepool { () throws -> StageH6 in
    let base = try verifiedH01(url(1),url(2))
    let face = try Painted.load(args[3],args[4],base.stage)
    _ = try BookScene.open(url(5),url(6),base.stage)
    let art = try TurnArt.read(url(7),url(8),url(5))
    let p = try StageH6(base,face)
    p.turn = try TurnPass(p,art)
    return p
  }
  let body = try Wardrobe(player,data,Seat(url(11),url(12)))
  if ["--hybrid-proof","--hybrid-stress"].contains(option) && args.count == 15 {
    try record(player,body,url(14),option == "--hybrid-stress")
  } else if option == "--anchors" && args.count == 15 {
    try anchors(player,body,url(14))
  } else if option == "--proof" && args.count == 15 {
    try verify(player,body,url(14))
  } else {
    try require(["","--soak","--pipe","--quiet","--hot","--swap","--window-proof"].contains(option),"mode")
    malloc_zone_pressure_relief(nil,0)
    NSApplication.shared.setActivationPolicy(option.isEmpty ? .regular : .accessory)
    let duration: Double? = option.isEmpty ? nil :
      (option == "--hot" || option == "--swap" || option == "--window-proof" ? 75 : option == "--quiet" ? 253 : 1813)
    try Review(player,body,seconds:duration).run()
  }
} catch {
  FileHandle.standardError.write(Data("\(error)\n".utf8))
  exit(1)
}
