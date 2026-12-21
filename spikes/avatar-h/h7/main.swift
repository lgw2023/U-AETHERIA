import AppKit
import CryptoKit

var args = CommandLine.arguments
// Finder entry. Only a local .app produced by make-preview.sh carries
// this path list. The same three signed packages are verified on launch.
if args.count == 1 || args[1].hasPrefix("-psn_") {
  if let url = Bundle.main.url(forResource: "Paths", withExtension: "plist"),
    let data = try? Data(contentsOf: url),
    let files = try? PropertyListDecoder().decode([String].self, from: data), files.count == 6
  {
    args = [args[0]] + files
  }
}
do {
  try require(
    args.count >= 7, "H7 BASE PIN H6 PIN SCENE PIN [--probe|--hot|--soak|--pipe|--quiet|--audit DIR|--movie DIR]")
  func url(_ i: Int) -> URL { URL(fileURLWithPath: args[i]) }
  let option = args.count > 7 ? args[7] : ""
  let (renderer, pass) = try autoreleasepool { () throws -> (StageH6, ReadingPass) in
    let base = try verifiedH01(url(1), url(2))
    let face = try Painted.load(args[3], args[4], base.stage)
    let player = try StageH6(base, face)
    if option == "--sign" && args.count == 10 {
      let data = try snapshot(url(8), 8 * MiB)
      let scene = try PropertyListDecoder().decode(BookScene.self, from: data)
      try scene.validate(base.stage)
      let key = try SecureEnclave.P256.Signing.PrivateKey(
        dataRepresentation: snapshot(url(9), 4096))
      try require(digest(key.publicKey.x963Representation) == BookScene.signer, "wrong enclave")
      let signature = try key.signature(for: data).derRepresentation
      try data.write(to: url(5), options: .withoutOverwriting)
      try signature.write(to: url(5).appendingPathExtension("sig"), options: .withoutOverwriting)
    }
    return (player, try ReadingPass(player, BookScene.open(url(5), url(6), base.stage)))
  }
  try renderer.prepareDisplay()
  if option == "--sign" {
    print("verified")
  } else if (option == "--audit" || option == "--movie") && args.count == 9 {
    try auditBooks(renderer, pass, url(8), movie: option == "--movie")
  } else {
    try require(["", "--probe", "--hot", "--soak", "--pipe", "--quiet"].contains(option), "option")
    malloc_zone_pressure_relief(nil, 0)
    NSApplication.shared.setActivationPolicy(option.isEmpty ? .regular : .accessory)
    let duration: Double? =
      option.isEmpty
      ? nil : (option == "--probe" ? 14 : option == "--hot" ? 75 : option == "--quiet" ? 240 : 1800)
    try Review(renderer, pass, seconds: duration).run()
  }
} catch {
  FileHandle.standardError.write(Data("\(error)\n".utf8))
  exit(1)
}
