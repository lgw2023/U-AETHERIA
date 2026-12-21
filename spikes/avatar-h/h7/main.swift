import AppKit
import CryptoKit

let args = CommandLine.arguments
do {
  try require(
    args.count >= 7, "H7 BASE PIN H6 PIN SCENE PIN [--probe|--hot|--soak|--pipe|--audit DIR]")
  func url(_ i: Int) -> URL { URL(fileURLWithPath: args[i]) }
  let option = args.count > 7 ? args[7] : ""
  let (renderer, pass) = try autoreleasepool { () throws -> (StageH6, ReadingPass) in
    let base = try verifiedH01(url(1), url(2))
    let bound = try snapshot(url(3), 4 * MiB)
    try require(digest(bound) == BookScene.overlay, "H6 digest")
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
  } else if option == "--audit" && args.count == 9 {
    try auditBooks(renderer, pass, url(8))
  } else {
    try require(["", "--probe", "--hot", "--soak", "--pipe"].contains(option), "option")
    malloc_zone_pressure_relief(nil, 0)
    NSApplication.shared.setActivationPolicy(option.isEmpty ? .regular : .accessory)
    let duration: Double? =
      option.isEmpty ? nil : (option == "--probe" ? 14 : option == "--hot" ? 75 : 1800)
    try Review(renderer, pass, seconds: duration).run()
  }
} catch {
  FileHandle.standardError.write(Data("\(error)\n".utf8))
  exit(1)
}
