import Foundation
import Security

enum ReviewDecision: Error { case noSession }

struct PhoneSession {
  private let label = "org.uaetheria.spike-c.privacy.c3-session"
  private var vault: Vault { Vault(service: label, account: "rotated") }
  private var leafQuery: [String: Any] {
    [kSecClass as String: kSecClassCertificate, kSecAttrLabel as String: label]
  }

  func clean() throws {
    for code in [vault.remove(), SecItemDelete(leafQuery as CFDictionary)]
    where code != errSecItemNotFound {
      try InstallationStore.check(code)
    }
    guard vault.read().0 == errSecItemNotFound,
      SecItemCopyMatching(leafQuery as CFDictionary, nil) == errSecItemNotFound
    else { throw BindingError.quarantine }
  }

  private func identity(_ pem: String, _ binding: Binding) throws -> SecIdentity {
    let lines = pem.split(separator: "\n").filter { !$0.hasPrefix("-----") }
    guard let der = Data(base64Encoded: lines.joined()),
      let cert = SecCertificateCreateWithData(nil, der as CFData)
    else { throw Failure.trust }
    var add = leafQuery
    add[kSecValueRef as String] = cert
    try InstallationStore.check(SecItemAdd(add as CFDictionary, nil))
    let query: [String: Any] = [
      kSecClass as String: kSecClassIdentity,
      kSecAttrLabel as String: label, kSecReturnRef as String: true,
    ]
    var ref: CFTypeRef?
    try InstallationStore.check(SecItemCopyMatching(query as CFDictionary, &ref))
    guard let ref, CFGetTypeID(ref) == SecIdentityGetTypeID() else { throw Failure.key }
    let identity = ref as! SecIdentity
    var leaf: SecCertificate?
    var key: SecKey?
    guard SecIdentityCopyCertificate(identity, &leaf) == errSecSuccess, let leaf,
      SecCertificateCopyData(leaf) as Data == der,
      SecIdentityCopyPrivateKey(identity, &key) == errSecSuccess, let key,
      try InstallationStore.fingerprint(key) == binding.fingerprint
    else { throw Failure.trust }
    return identity
  }

  func exercise(
    _ wire: Transport, _ challenge: Fields, _ proof: Fields, binding: Binding,
    current: () -> Bool, record: (String) -> Void
  ) throws {
    try clean()
    do {
      try run(wire, challenge, proof, binding: binding, current: current, record: record)
    } catch {
      try clean()
      record("session-clean")
      throw error
    }
    try clean()
    record("session-clean")
  }

  private func run(
    _ wire: Transport, _ challenge: Fields, _ proof: Fields, binding: Binding,
    current: () -> Bool, record: (String) -> Void
  ) throws {
    var body = challenge
    body.merge(proof) { _, new in new }
    body.merge([
      "request": UUID().uuidString, "label": "C3 iPhone", "platform": "iOS", "version": "3",
    ]) { _, new in new }
    let pending = try wire.call("redeem", body)
    guard pending["result"] == "pending", let pem = pending["certificate"] else {
      throw Failure.trust
    }
    let identity = try identity(pem, binding)
    func request(_ route: String, _ body: Fields = [:]) throws -> Fields {
      guard current() else { throw CancellationError() }
      return try wire.call(route, body, identity: identity)
    }
    func op() -> Fields { ["operation": UUID().uuidString] }
    guard try request("status")["result"] == "pending",
      try request("bootstrap", op())["result"] == "unavailable"
    else { throw Failure.trust }
    record("pending-no-session")
    let deadline = ProcessInfo.processInfo.systemUptime + 85
    while true {
      let result = try request("status")["result"]
      if result == "approved" { break }
      if result == "unavailable" {
        record("no-approval")
        throw ReviewDecision.noSession
      }
      guard result == "pending", ProcessInfo.processInfo.systemUptime < deadline else {
        throw Failure.transport
      }
      Thread.sleep(forTimeInterval: 0.3)
    }
    let first = try request("bootstrap", op())
    guard first["result"] == "issued", let firstRefresh = first["refresh"] else {
      throw Failure.trust
    }
    let rotated = try request("refresh", ["operation": UUID().uuidString, "refresh": firstRefresh])
    guard rotated["result"] == "issued", let access = rotated["access"] else { throw Failure.trust }
    try InstallationStore.check(vault.save(JSONEncoder().encode(rotated)))
    guard let data = vault.read().1, try JSONDecoder().decode(Fields.self, from: data) == rotated,
      try request("check", ["access": access])["result"] == "pairing.status"
    else { throw Failure.trust }
    record("rotated")
    for tokens in [first, rotated] {
      guard let a = tokens["access"], let r = tokens["refresh"],
        try request("check", ["access": a])["result"] == "unavailable",
        try request("refresh", ["refresh": r, "operation": UUID().uuidString])["result"]
          == "unavailable"
      else { throw Failure.trust }
    }
    record("revoked-four-denials")
  }
}
