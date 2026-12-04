import CryptoKit
import Foundation
import Network
import Security

// Only a synthetic value under an exact, run-specific service/account.
struct Vault {
  let service: String
  let account: String

  var query: [String: Any] {
    [
      kSecClass as String: kSecClassGenericPassword,
      kSecAttrService as String: service, kSecAttrAccount as String: account,
    ]
  }
  func read() -> (OSStatus, Data?) {
    var q = query
    q[kSecReturnData as String] = true
    var value: CFTypeRef?
    let status = SecItemCopyMatching(q as CFDictionary, &value)
    return (status, value as? Data)
  }
  func save(_ data: Data, accessibility: CFString = kSecAttrAccessibleWhenUnlockedThisDeviceOnly)
    -> OSStatus
  {
    var q = query
    q[kSecValueData as String] = data
    q[kSecAttrAccessible as String] = accessibility
    return SecItemAdd(q as CFDictionary, nil)
  }
  func remove() -> OSStatus { SecItemDelete(query as CFDictionary) }
}

func keyProbe(run: String, mode: String, marker: URL) throws -> [String: Any] {
  let service = "org.uaetheria.spike-c." + run
  let vault = Vault(service: service, account: "software-install")
  let blob = Vault(service: service, account: "enclave-reference")
  let token = Vault(service: service, account: "session-fixture")
  var r: [String: Any] = [:]
  let old = vault.read()
  r["initialRead"] = old.0
  r["markerPresent"] = FileManager.default.fileExists(atPath: marker.path)
  if mode == "clean" {
    for item in [vault, blob, token] { _ = item.remove() }
    r["finalRead"] = [vault, blob, token].map { $0.read().0 }
    if FileManager.default.fileExists(atPath: marker.path) {
      try FileManager.default.removeItem(at: marker)
    }
    return r
  }
  // Orphaned items after reinstall belong to the previous install. Never adopt them.
  guard old.0 == errSecSuccess || old.0 == errSecItemNotFound else { return r }
  for item in [vault, blob, token] {
    let status = item.remove()
    guard status == errSecSuccess || status == errSecItemNotFound else {
      r["deleteError"] = status
      return r
    }
  }
  try Data(UUID().uuidString.utf8).write(to: marker, options: .atomic)
  let software = P256.Signing.PrivateKey()
  r["softwareSave"] = vault.save(software.rawRepresentation)
  if let bytes = vault.read().1 {
    let recovered = try P256.Signing.PrivateKey(rawRepresentation: bytes)
    let data = Data("synthetic possession check".utf8)
    r["softwareExportAndSign"] = software.publicKey.isValidSignature(
      try recovered.signature(for: data), for: data)
    r["newKeyDiffers"] = old.1.map { $0 != bytes } ?? true
  }
  let first = Data(UUID().uuidString.utf8)
  let second = Data(UUID().uuidString.utf8)
  r["tokenSave"] = token.save(first)
  r["tokenRotate"] = SecItemUpdate(
    token.query as CFDictionary, [kSecValueData as String: second] as CFDictionary)
  r["tokenReadRotated"] = token.read().1 == second
  r["tokenDelete"] = token.remove()
  r["tokenAfterDelete"] = token.read().0
  #if os(iOS)
    var forbidden = token.query
    forbidden[kSecAttrAccessGroup as String] = "org.uaetheria.spike-c.unassigned"
    forbidden[kSecValueData as String] = second
    let forbiddenStatus = SecItemAdd(forbidden as CFDictionary, nil)
    r["unentitledGroupAdd"] = forbiddenStatus
    if forbiddenStatus == errSecSuccess {
      forbidden.removeValue(forKey: kSecValueData as String)
      _ = SecItemDelete(forbidden as CFDictionary)
    }
  #endif
  let passcode = Vault(service: service, account: "passcode-fixture")
  r["passcodeClassAdd"] = passcode.save(
    first, accessibility: kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly)
  r["passcodeClassDelete"] = passcode.remove()
  r["secureEnclaveAvailable"] = SecureEnclave.isAvailable
  if SecureEnclave.isAvailable {
    var failure: Unmanaged<CFError>?
    let attributes: [String: Any] = [
      kSecAttrKeyType as String: kSecAttrKeyTypeECSECPrimeRandom,
      kSecAttrKeySizeInBits as String: 256,
      kSecAttrTokenID as String: kSecAttrTokenIDSecureEnclave,
      kSecPrivateKeyAttrs as String: [kSecAttrIsPermanent as String: false],
    ]
    if let hardware = SecKeyCreateRandomKey(attributes as CFDictionary, &failure) {
      let raw = SecKeyCopyExternalRepresentation(hardware, &failure)
      r["hardwareExternalRepresentationAvailable"] = raw != nil
      r["hardwareExportStatus"] = failure.map { CFErrorGetCode($0.takeRetainedValue()) } ?? 0
    } else {
      r["hardwareCreateStatus"] = failure.map { CFErrorGetCode($0.takeRetainedValue()) } ?? 0
    }
    do {
      let agreement = try SecureEnclave.P256.KeyAgreement.PrivateKey()
      let peer = P256.KeyAgreement.PrivateKey()
      let mutual = try agreement.sharedSecretFromKeyAgreement(with: peer.publicKey)
      let reverse = try peer.sharedSecretFromKeyAgreement(with: agreement.publicKey)
      r["hardwareAgreement"] = mutual == reverse
      let key = try SecureEnclave.P256.Signing.PrivateKey()
      r["referenceSave"] = blob.save(key.dataRepresentation)
      if let wrapped = blob.read().1 {
        let reopened = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: wrapped)
        r["referenceSign"] = key.publicKey.isValidSignature(
          try reopened.signature(for: second), for: second)
        r["referenceAsRawPrivateKey"] =
          (try? P256.Signing.PrivateKey(rawRepresentation: wrapped)) != nil
      }
    } catch {
      r["enclaveError"] = (error as NSError).code
      r["enclaveErrorDomain"] = (error as NSError).domain
    }
  }
  return r
}

struct Candidate: Codable {
  let name: String
  let port: UInt16
  let dns: String
  let expected: Bool
}

// The QR selects this exact local CA and Host DNS identity. Only the isolated test
// runner supplies these public inputs. No network-provided anchor or hostname.
func parameters(
  dns: String, anchor: SecCertificate, queue: DispatchQueue,
  systemDefault: Bool = false, identity: SecIdentity? = nil,
  rejected: @escaping (CFIndex) -> Void
) -> NWParameters {
  let options = NWProtocolTLS.Options()
  sec_protocol_options_set_min_tls_protocol_version(options.securityProtocolOptions, .TLSv13)
  sec_protocol_options_set_tls_server_name(options.securityProtocolOptions, dns)
  sec_protocol_options_set_verify_block(
    options.securityProtocolOptions,
    { _, wrapper, finish in
      let trust = sec_trust_copy_ref(wrapper).takeRetainedValue()
      let policy = SecPolicyCreateSSL(true, dns as CFString)
      if systemDefault {
        var error: CFError?
        let accepted =
          SecTrustSetPolicies(trust, policy) == errSecSuccess
          && SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess
          && SecTrustEvaluateWithError(trust, &error)

        finish(accepted)
        if !accepted { rejected(error.map { CFErrorGetCode($0) } ?? 0) }
        return
      }
      guard SecTrustSetPolicies(trust, policy) == errSecSuccess,
        SecTrustSetAnchorCertificates(trust, [anchor] as CFArray) == errSecSuccess,
        SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
        SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess
      else {
        finish(false)
        return
      }
      var error: CFError?
      let accepted = SecTrustEvaluateWithError(trust, &error)
      finish(accepted)
      if !accepted { rejected(error.map { CFErrorGetCode($0) } ?? 0) }
    }, queue)
  if let identity, let wrapped = sec_identity_create(identity) {
    sec_protocol_options_set_local_identity(options.securityProtocolOptions, wrapped)
  }
  return NWParameters(tls: options, tcp: .init())
}

func tlsProbe(_ candidate: Candidate, anchor: SecCertificate, endpoint: NWEndpoint? = nil) -> String
{
  let queue = DispatchQueue(label: "org.uaetheria.spike.verify")
  let done = DispatchSemaphore(value: 0)
  var result = "timeout"
  let config = parameters(
    dns: candidate.dns, anchor: anchor, queue: queue,
    systemDefault: candidate.name == "system-default"
  ) { code in
    result = "rejected SecTrust " + String(code)
    done.signal()
  }
  let address =
    endpoint ?? .hostPort(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: candidate.port)!)
  let conn = NWConnection(to: address, using: config)
  conn.stateUpdateHandler = { state in
    switch state {
    case .ready:
      result = "ready"
      done.signal()
    case .failed(let error):
      if result == "timeout" { result = "failed " + String(describing: error) }
      done.signal()
    default: break
    }
  }
  conn.start(queue: queue)
  _ = done.wait(timeout: .now() + 5)
  return queue.sync {
    conn.stateUpdateHandler = nil
    conn.cancel()
    return result
  }
}

struct Inputs: Codable {
  var session: Bool? = nil
  var expires: Double? = nil
  let run: String
  let anchor: Data
  let candidates: [Candidate]
}
func probe(_ inputs: Inputs, mode: String, marker: URL) throws -> [String: Any] {
  var report = try keyProbe(run: inputs.run, mode: mode, marker: marker)
  if mode != "clean", let anchor = SecCertificateCreateWithData(nil, inputs.anchor as CFData) {
    report["tls"] = inputs.candidates.map { candidate in
      ["case": candidate.name, "result": tlsProbe(candidate, anchor: anchor)]
    }
  }
  return report
}
