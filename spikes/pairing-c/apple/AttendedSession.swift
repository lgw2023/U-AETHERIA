import Foundation
import Network
import Security

// The device keeps session credentials in memory for this single ceremony.
extension PhoneProbe {
  func attendedSession() throws {
    let (inputs, anchor) = try publicInputs()
    guard inputs.expires != nil, let candidate = inputs.candidates.first else {
      throw BindingError.invalid
    }
    let transport = Transport(
      endpoint: .service(
        name: "IOS13-" + inputs.run, type: "_uae-spike._tcp", domain: "local.", interface: nil),
      dns: candidate.dns, anchor: anchor)
    let store = try installation()
    let (binding, key) = try store.load()
    let q = try transport.call("challenge", [:])
    var body = try InstallationStore.proof(q, binding: binding, key: key)
    for (k, v) in q { body[k] = v }
    body.merge([
      "request": UUID().uuidString, "label": "C2 iPhone", "platform": "iOS", "version": "closure",
    ]) { _, v in v }
    let reply = try transport.call("redeem", body)
    guard reply["result"] == "pending", let text = reply["certificate"],
      let der = Data(
        base64Encoded: text.split(separator: "\n").filter { !$0.hasPrefix("-----") }.joined()),
      let cert = SecCertificateCreateWithData(nil, der as CFData)
    else { throw Failure.trust }
    let label = "org.uaetheria.spike-c.privacy.attended." + inputs.run
    let item: [String: Any] = [
      kSecClass as String: kSecClassCertificate, kSecAttrLabel as String: label,
    ]
    var add = item
    add[kSecValueRef as String] = cert
    try InstallationStore.check(SecItemAdd(add as CFDictionary, nil))
    defer {
      let removed = SecItemDelete(item as CFDictionary)
      receipt(
        "session-clean",
        [
          "run": inputs.run, "deleteCode": removed,
          "readCode": SecItemCopyMatching(item as CFDictionary, nil),
        ])
    }
    var ref: CFTypeRef?
    let identityQuery: [String: Any] = [
      kSecClass as String: kSecClassIdentity, kSecAttrLabel as String: label,
      kSecReturnRef as String: true,
    ]
    try InstallationStore.check(SecItemCopyMatching(identityQuery as CFDictionary, &ref))
    guard let ref, CFGetTypeID(ref) == SecIdentityGetTypeID() else { throw Failure.key }
    let identity = ref as! SecIdentity
    var exact: SecCertificate?
    try InstallationStore.check(SecIdentityCopyCertificate(identity, &exact))
    guard let exact, SecCertificateCopyData(exact) as Data == der else { throw Failure.trust }
    func request(_ route: String, _ fields: Fields = [:]) throws -> Fields {
      guard Date().timeIntervalSince1970 < inputs.expires! else { throw Failure.trust }
      return try transport.call(route, fields, identity: identity)
    }
    guard try request("bootstrap", ["operation": UUID().uuidString])["result"] == "unavailable"
    else { throw Failure.trust }
    receipt("session-pending", ["run": inputs.run, "spkiSHA256": binding.fingerprint])
    let deadline = ProcessInfo.processInfo.systemUptime + 100
    while try request("status")["result"] != "approved" {
      guard ProcessInfo.processInfo.systemUptime < deadline else { throw Failure.trust }
      Thread.sleep(forTimeInterval: 0.4)
    }
    let first = try request("bootstrap", ["operation": UUID().uuidString])
    guard let refresh = first["refresh"], let old = first["access"] else { throw Failure.trust }
    let next = try request("refresh", ["operation": UUID().uuidString, "refresh": refresh])
    guard let access = next["access"], let fresh = next["refresh"],
      try request("check", ["access": old])["result"] == "unavailable",
      try request("check", ["access": access])["result"] == "pairing.status"
    else { throw Failure.trust }
    let revokeEnd = ProcessInfo.processInfo.systemUptime + 15
    while try request("check", ["access": access])["result"] != "unavailable" {
      guard ProcessInfo.processInfo.systemUptime < revokeEnd else { throw Failure.trust }
      Thread.sleep(forTimeInterval: 0.2)
    }
    for token in [refresh, fresh] {
      guard
        try request("refresh", ["operation": UUID().uuidString, "refresh": token])["result"]
          == "unavailable"
      else { throw Failure.trust }
    }
    receipt(
      "session-complete",
      [
        "run": inputs.run, "spkiSHA256": binding.fingerprint,
        "pendingDenied": true, "rotated": true, "revoked": true,
      ])
  }
}
