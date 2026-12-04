import CryptoKit
import Foundation
import Security

enum BindingError: Error { case quarantine, locked, invalid }
struct Binding: Codable, Equatable {
  let installation: UUID
  let marker: UUID
  let fingerprint: String
}

struct InstallationStore {
  let service: String
  let markerURL: URL
  var record: Vault { Vault(service: service, account: "c2-binding") }
  var keyQuery: [String: Any] {
    [
      kSecClass as String: kSecClassKey, kSecAttrKeyClass as String: kSecAttrKeyClassPrivate,
      kSecAttrApplicationTag as String: Data((service + ".key").utf8),
    ]
  }
  static func check(_ code: OSStatus) throws {
    if code == errSecInteractionNotAllowed || code == errSecAuthFailed { throw BindingError.locked }
    guard code == errSecSuccess else {
      throw NSError(domain: NSOSStatusErrorDomain, code: Int(code))
    }
  }
  func clean() throws {
    for code in [record.remove(), SecItemDelete(keyQuery as CFDictionary)]
    where code != errSecItemNotFound {
      try Self.check(code)
    }
    if FileManager.default.fileExists(atPath: markerURL.path) {
      try FileManager.default.removeItem(at: markerURL)
    }
    try requireMissing()
  }
  func requireMissing() throws {
    do {
      _ = try markerURL.resourceValues(forKeys: [.isRegularFileKey])
      throw BindingError.quarantine
    } catch let error as CocoaError where error.code == .fileReadNoSuchFile {}
    guard record.read().0 == errSecItemNotFound,
      SecItemCopyMatching(keyQuery as CFDictionary, nil) == errSecItemNotFound
    else { throw BindingError.quarantine }
  }
  private func verifyMarker() throws {
    let fresh = URL(fileURLWithPath: markerURL.path)
    guard try fresh.resourceValues(forKeys: [.isExcludedFromBackupKey]).isExcludedFromBackup == true
    else { throw BindingError.quarantine }
  }
  func load(setExcluded: (inout URL, URLResourceValues) throws -> Void = { try $0.setResourceValues($1) },
            readRecord: (() -> (OSStatus, Data?))? = nil) throws -> (Binding, SecKey) {
    let stored = readRecord?() ?? record.read()
    if stored.0 != errSecItemNotFound { try Self.check(stored.0) }
    // Only an actual ENOENT starts a fresh installation. Protected/corrupt data fails closed.
    let data: Data?
    do { data = try Data(contentsOf: markerURL) } catch let e as CocoaError
      where e.code == .fileReadNoSuchFile
    { data = nil }
    if let data {
      try verifyMarker()
      let marker = try JSONDecoder().decode(Binding.self, from: data)
      guard let bytes = stored.1, try JSONDecoder().decode(Binding.self, from: bytes) == marker
      else {
        throw BindingError.quarantine
      }
      var q = keyQuery
      q[kSecReturnRef as String] = true
      var ref: CFTypeRef?
      try Self.check(SecItemCopyMatching(q as CFDictionary, &ref))
      let key = ref as! SecKey
      try Self.checkNonexportable(key)
      guard try Self.fingerprint(key) == marker.fingerprint else { throw BindingError.quarantine }
      return (marker, key)
    }
    // An orphan can survive uninstall. Retire only our exact items before creating a new key.
    try clean()
    var error: Unmanaged<CFError>?
    guard
      let acl = SecAccessControlCreateWithFlags(
        nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly, .privateKeyUsage, &error
      )
    else { throw error!.takeRetainedValue() }
    let attrs: [String: Any] = [
      kSecAttrKeyType as String: kSecAttrKeyTypeECSECPrimeRandom,
      kSecAttrKeySizeInBits as String: 256,
      kSecAttrTokenID as String: kSecAttrTokenIDSecureEnclave,
      kSecPrivateKeyAttrs as String: [
        kSecAttrIsPermanent as String: true,
        kSecAttrApplicationTag as String: keyQuery[kSecAttrApplicationTag as String]!,
        kSecAttrAccessControl as String: acl,
      ],
    ]
    guard let key = SecKeyCreateRandomKey(attrs as CFDictionary, &error) else {
      throw error!.takeRetainedValue()
    }
    try Self.checkNonexportable(key)
    let binding = Binding(
      installation: UUID(), marker: UUID(), fingerprint: try Self.fingerprint(key))
    let bytes = try JSONEncoder().encode(binding)
    try bytes.write(to: markerURL, options: [.atomic, .completeFileProtection])
    var url = markerURL
    var values = URLResourceValues()
    values.isExcludedFromBackup = true
    try setExcluded(&url, values)
    try verifyMarker()
    try Self.check(record.save(bytes))
    return (binding, key)
  }
  static func checkNonexportable(_ key: SecKey) throws {
    var error: Unmanaged<CFError>?
    guard SecKeyCopyExternalRepresentation(key, &error) == nil, error != nil else {
      throw BindingError.quarantine
    }
  }
  static func publicKey(_ key: SecKey) throws -> P256.Signing.PublicKey {
    var error: Unmanaged<CFError>?
    guard let pub = SecKeyCopyPublicKey(key),
      let point = SecKeyCopyExternalRepresentation(pub, &error) as Data?
    else { throw BindingError.invalid }
    return try P256.Signing.PublicKey(x963Representation: point)
  }
  static func fingerprint(_ key: SecKey) throws -> String {
    try SHA256.hash(data: publicKey(key).derRepresentation).map { String(format: "%02x", $0) }
      .joined()
  }
  func proof(_ challenge: [String: String]) throws -> [String: String] {
    let (binding, key) = try load()
    return try Self.proof(challenge, binding: binding, key: key)
  }
  static func proof(_ challenge: [String: String], binding: Binding, key: SecKey) throws -> [String:
    String]
  {
    guard let host = challenge["host"], let id = challenge["id"], let nonce = challenge["nonce"],
      let cap = challenge["cap"]
    else { throw BindingError.invalid }
    let fields = [
      "protocol": "uaetheria-install-c2",
      "installation": binding.installation.uuidString.lowercased(),
      "marker": binding.marker.uuidString.lowercased(), "fingerprint": binding.fingerprint,
      "host": host, "challenge": id, "nonce": nonce, "cap": cap,
    ]
    let bytes = try JSONEncoder().encode(fields)
    var error: Unmanaged<CFError>?
    guard
      let signature = SecKeyCreateSignature(
        key, .ecdsaSignatureMessageX962SHA256, bytes as CFData, &error)
    else {
      throw error!.takeRetainedValue()
    }
    return [
      "statement": bytes.base64EncodedString(),
      "signature": (signature as Data).base64EncodedString(),
      "public": try Self.publicKey(key).derRepresentation.base64EncodedString(),
    ]
  }
}
