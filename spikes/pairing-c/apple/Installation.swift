import Foundation
import Network
import Security

// This simulated installation accepts fixture coordination on its private stdin.
// Stdout carries only public key, signature and non-secret outcomes.
func input() throws -> Fields {
  guard let line = readLine(), line.utf8.count < 16384 else { throw Failure.input }
  return try JSONDecoder().decode(Fields.self, from: Data(line.utf8))
}
func emit(_ fields: Fields) throws {
  let data = try JSONEncoder().encode(fields)
  FileHandle.standardOutput.write(data + Data([10]))
}
func bytes(_ fields: Fields, _ name: String) throws -> Data {
  guard let encoded = fields[name], let result = Data(base64Encoded: encoded) else {
    throw Failure.input
  }
  return result
}
func ok(_ code: OSStatus) throws { if code != 0 { throw Failure.status(code) } }

@main struct Installation {
  static func run() throws {
    let setup = try input()
    guard let run = setup["run"], UUID(uuidString: run) != nil,
      let dns = setup["dns"], let port = NWEndpoint.Port(setup["port"] ?? ""),
      let anchor = SecCertificateCreateWithData(nil, try bytes(setup, "anchor") as CFData)
    else { throw Failure.input }
    let transport = Transport(
      endpoint: .hostPort(host: "127.0.0.1", port: port), dns: dns, anchor: anchor)
    let label = "org.uaetheria.spike-c." + run
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(run)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: directory) }
    let store = InstallationStore(
      service: label, markerURL: directory.appendingPathComponent("binding"))
    let keyQuery = store.keyQuery
    let certQuery: [String: Any] = [
      kSecClass as String: kSecClassCertificate, kSecAttrLabel as String: label,
    ]
    let vault = Vault(service: label, account: "issued-session")
    defer {
      _ = vault.remove()
      SecItemDelete(certQuery as CFDictionary)
      SecItemDelete(keyQuery as CFDictionary)
    }
    defer { try? store.clean() }
    let challenge = try input()
    let (binding, _) = try store.load()
    let proof = try store.proof(challenge)
    try emit([
      "installation": binding.installation.uuidString.lowercased(),
      "fingerprint": binding.fingerprint,
    ])
    let issued = try transport.call("redeem", challenge.merging(proof) { _, new in new })
    guard issued["result"] == "pending", let pem = issued["certificate"] else {
      throw Failure.trust
    }
    let text = pem.split(separator: "\n").filter { !$0.hasPrefix("-----") }.joined()
    guard let der = Data(base64Encoded: text),
      let cert = SecCertificateCreateWithData(nil, der as CFData)
    else { throw Failure.trust }
    var add = certQuery
    add[kSecValueRef as String] = cert
    try ok(SecItemAdd(add as CFDictionary, nil))
    let query: [String: Any] = [
      kSecClass as String: kSecClassIdentity, kSecAttrLabel as String: label,
      kSecReturnRef as String: true,
    ]
    var ref: CFTypeRef?
    try ok(SecItemCopyMatching(query as CFDictionary, &ref))
    guard let ref, CFGetTypeID(ref) == SecIdentityGetTypeID() else { throw Failure.key }
    let identity = ref as! SecIdentity
    var leaf: SecCertificate?
    try ok(SecIdentityCopyCertificate(identity, &leaf))
    guard let leaf, SecCertificateCopyData(leaf) as Data == der else { throw Failure.trust }
    let pending = try transport.call("status", [:], identity: identity)
    let denied = try transport.call(
      "bootstrap", ["operation": UUID().uuidString], identity: identity)
    guard pending["result"] == "pending", denied["result"] == "unavailable" else {
      throw Failure.trust
    }
    try emit(["state": "pending-no-session"])
    guard try input()["action"] == "continue" else { throw Failure.input }
    let session = try transport.call(
      "bootstrap", ["operation": UUID().uuidString], identity: identity)
    guard session["result"] == "issued" else { throw Failure.trust }
    try ok(vault.save(JSONEncoder().encode(session)))
    guard let stored = vault.read().1 else { throw Failure.key }
    let original = try JSONDecoder().decode(Fields.self, from: stored)
    guard let refresh = original["refresh"], let access = original["access"] else {
      throw Failure.key
    }
    let rotated = try transport.call(
      "refresh", ["operation": UUID().uuidString, "refresh": refresh], identity: identity)
    guard rotated["result"] == "issued", let new = rotated["access"] else { throw Failure.trust }
    let update = [kSecValueData as String: try JSONEncoder().encode(rotated)]
    try ok(SecItemUpdate(vault.query as CFDictionary, update as CFDictionary))
    guard let reread = vault.read().1,
      try JSONDecoder().decode(Fields.self, from: reread) == rotated,
      try transport.call("check", ["access": access], identity: identity)["result"]
        == "unavailable",
      try transport.call("check", ["access": new], identity: identity)["result"] == "pairing.status"
    else { throw Failure.trust }
    try emit(["state": "issued-stored-rotated"])
    guard try input()["action"] == "reconnect",
      try transport.call("check", ["access": new], identity: identity)["result"] == "unavailable"
    else { throw Failure.trust }
    try ok(vault.remove())
    try ok(SecItemDelete(certQuery as CFDictionary))
    try ok(SecItemDelete(keyQuery as CFDictionary))
    guard vault.read().0 == errSecItemNotFound,
      SecItemCopyMatching(certQuery as CFDictionary, nil) == errSecItemNotFound,
      SecItemCopyMatching(keyQuery as CFDictionary, nil) == errSecItemNotFound
    else { throw Failure.key }
    try emit(["state": "revoked-clean"])
  }

  static func main() {
    do { try run() } catch {
      // Print no request data or OS descriptions that could embed it.
      if case Failure.status(let code) = error {
        FileHandle.standardError.write(Data("Security status \(code)\n".utf8))
      }
      exit(1)
    }
  }
}
