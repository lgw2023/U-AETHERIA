import CryptoKit
import Foundation
import LocalAuthentication
import Security

// Linked only into the closure signer. There is no command-line signing entry point.
struct HostRoot {
  let store: SecKeychain
  let context = LAContext()
  init() throws {
    guard ProcessInfo.processInfo.environment["C2_TEST_KEYCHAIN"] == ClosureConfig.keychain,
      !ClosureConfig.keychain.isEmpty
    else { throw ClosureError.denied }
    var opened: SecKeychain?
    try Self.check(SecKeychainSetUserInteractionAllowed(false))
    try Self.check(SecKeychainOpen(ClosureConfig.keychain, &opened))
    guard let opened else { throw ClosureError.denied }
    store = opened
    context.interactionNotAllowed = true
  }
  static func check(_ status: OSStatus) throws {
    guard status == errSecSuccess else {
      throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
    }
  }
  var query: [String: Any] {
    [
      kSecClass as String: kSecClassGenericPassword,
      kSecAttrService as String: "org.uaetheria.spike-c2.closure.root",
      kSecAttrAccount as String: ClosureConfig.generation,
      kSecMatchSearchList as String: [store],
    ]
  }
  func wrapped() throws -> Data {
    var q = query
    q[kSecReturnData as String] = true
    var value: CFTypeRef?
    try Self.check(SecItemCopyMatching(q as CFDictionary, &value))
    guard let bytes = value as? Data else { throw ClosureError.denied }
    return bytes
  }
  func outerACL() throws {
    var q = query
    q[kSecReturnRef as String] = true
    var item: CFTypeRef?
    try Self.check(SecItemCopyMatching(q as CFDictionary, &item))
    guard let item, outerAccess(Unmanaged.passUnretained(item).toOpaque()) > 0 else {
      throw ClosureError.denied
    }
  }
  func open() throws -> SecureEnclave.P256.Signing.PrivateKey {
    try SecureEnclave.P256.Signing.PrivateKey(
      dataRepresentation: wrapped(), authenticationContext: context)
  }
  func bootstrap() throws -> SecureEnclave.P256.Signing.PrivateKey {
    guard SecItemCopyMatching(query as CFDictionary, nil) == errSecItemNotFound else {
      throw ClosureError.denied
    }
    var error: Unmanaged<CFError>?
    guard
      let acl = SecAccessControlCreateWithFlags(
        nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
        .privateKeyUsage, &error)
    else { throw error!.takeRetainedValue() }
    let key = try SecureEnclave.P256.Signing.PrivateKey(
      accessControl: acl, authenticationContext: context)
    try save(key.dataRepresentation)
    return key
  }
  private func save(_ data: Data) throws {
    var q = query
    q.removeValue(forKey: kSecMatchSearchList as String)
    q[kSecUseKeychain as String] = store
    var access: SecAccess?
    try Self.check(SecAccessCreate("C2 synthetic root" as CFString, nil, &access))
    guard let access else { throw ClosureError.denied }
    q[kSecAttrAccess as String] = access
    q[kSecValueData as String] = data
    try Self.check(SecItemAdd(q as CFDictionary, nil))
  }
  func remove() throws { try Self.check(SecItemDelete(query as CFDictionary)) }

  // Management-only, synthetic same-hardware lifecycle probe. Bytes live only on this stack.
  func checkRestore() throws {
    let bytes = try wrapped()
    let before = try open().publicKey
    try remove()
    guard SecItemCopyMatching(query as CFDictionary, nil) == errSecItemNotFound else {
      throw ClosureError.denied
    }
    let recovered = try SecureEnclave.P256.Signing.PrivateKey(
      dataRepresentation: bytes, authenticationContext: context)
    guard recovered.publicKey.derRepresentation == before.derRepresentation else {
      throw ClosureError.denied
    }
    try save(bytes)
  }
}
