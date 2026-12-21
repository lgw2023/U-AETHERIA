import Foundation
import CryptoKit
let dir = URL(fileURLWithPath:CommandLine.arguments[1])
let handle=dir.appendingPathComponent("wrapped")
let key: SecureEnclave.P256.Signing.PrivateKey
if FileManager.default.fileExists(atPath:handle.path) {
 key=try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation:Data(contentsOf:handle))
} else {
 key=try SecureEnclave.P256.Signing.PrivateKey()
 try key.dataRepresentation.write(to:handle,options:.withoutOverwriting)
 try key.publicKey.x963Representation.write(to:dir.appendingPathComponent("turn.pub"),options:.withoutOverwriting)
}
if CommandLine.arguments.count>2 {
 let file=URL(fileURLWithPath:CommandLine.arguments[2])
 let sig=try key.signature(for:Data(contentsOf:file))
 try sig.derRepresentation.write(to:file.appendingPathExtension("sig"),options:.withoutOverwriting)
}
