import CryptoKit
import Foundation
import LocalAuthentication
import Security

// Run-specific Keychain service. Public output is a point or an X.509 signature.
func run() throws {
  let args = CommandLine.arguments
  guard args.count == 3, let id = UUID(uuidString: args[2]) else {
    throw CocoaError(.coderInvalidValue)
  }
  let context = LAContext()
  context.interactionNotAllowed = true
  var q: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrService as String: "org.uaetheria.spike-c2.host-root",
    kSecAttrAccount as String: id.uuidString, kSecUseAuthenticationContext as String: context,
  ]
  func check(_ status: OSStatus) throws {
    guard status == 0 else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
  }
  var store: SecKeychain?
  if let path = ProcessInfo.processInfo.environment["C2_TEST_KEYCHAIN"] {
    try check(SecKeychainSetUserInteractionAllowed(false))
    try check(SecKeychainOpen(path, &store))
    q[kSecMatchSearchList as String] = [store!]
  }
  if args[1] == "delete" {
    try check(SecItemDelete(q as CFDictionary))
    return
  }
  if args[1] == "denied" {
    q[kSecUseDataProtectionKeychain as String] = true
    q[kSecAttrAccessGroup as String] = "org.uaetheria.spike-c2.unassigned"
  }
  q[kSecReturnData as String] = true
  var ref: CFTypeRef?
  let status = SecItemCopyMatching(q as CFDictionary, &ref)
  let key: SecureEnclave.P256.Signing.PrivateKey
  if args[1] == "create" {
    guard status == errSecItemNotFound else {
      try check(status == 0 ? errSecDuplicateItem : status)
      return
    }
    var error: Unmanaged<CFError>?
    guard
      let acl = SecAccessControlCreateWithFlags(
        nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
        .privateKeyUsage, &error)
    else { throw error!.takeRetainedValue() }
    key = try SecureEnclave.P256.Signing.PrivateKey(
      accessControl: acl, authenticationContext: context)
    q.removeValue(forKey: kSecReturnData as String)
    q.removeValue(forKey: kSecMatchSearchList as String)
    if let store { q[kSecUseKeychain as String] = store }
    q[kSecValueData as String] = key.dataRepresentation
    try check(SecItemAdd(q as CFDictionary, nil))
  } else {
    try check(status)
    guard let wrapped = ref as? Data else { throw CocoaError(.coderInvalidValue) }
    key = try SecureEnclave.P256.Signing.PrivateKey(
      dataRepresentation: wrapped, authenticationContext: context)
    if args[1] == "export-check" {
      guard (try? P256.Signing.PrivateKey(rawRepresentation: wrapped)) == nil,
        (try? P256.Signing.PrivateKey(derRepresentation: wrapped)) == nil
      else { throw CocoaError(.coderInvalidValue) }
      print("raw and PKCS8 decode rejected")
      return
    }
  }
  let result: Data
  switch args[1] {
  case "sign":
    let tbs = FileHandle.standardInput.readDataToEndOfFile()
    guard !tbs.isEmpty, tbs.count <= 8192 else { throw CocoaError(.coderInvalidValue) }
    result = try key.signature(for: tbs).derRepresentation
  case "public", "create": result = key.publicKey.x963Representation
  default: throw CocoaError(.coderInvalidValue)
  }
  FileHandle.standardOutput.write(result)
}
do { try run() } catch {
  fputs("Security status \((error as NSError).code)\n", stderr)
  exit(1)
}
