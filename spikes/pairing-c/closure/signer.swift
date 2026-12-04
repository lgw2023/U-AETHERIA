import CryptoKit
import Darwin
import Foundation
import Security

enum ClosureError: Error { case denied }

// Only internal constants, hex, numeric values and previously validated UUIDs enter these SQL statements.
final class Ledger {
  var db: OpaquePointer?
  init(_ create: Bool) throws {
    let flags = SQLITE_OPEN_READWRITE | (create ? SQLITE_OPEN_CREATE : 0)
    guard sqlite3_open_v2(ClosureConfig.ledger, &db, flags, nil) == SQLITE_OK else {
      throw ClosureError.denied
    }
    sqlite3_busy_timeout(db, 1200)
    try exec("PRAGMA synchronous=FULL")
    try exec("BEGIN IMMEDIATE")
  }
  deinit { sqlite3_close(db) }
  func exec(_ sql: String) throws {
    guard sqlite3_exec(db, sql, nil, nil, nil) == SQLITE_OK else { throw ClosureError.denied }
  }
  func row(_ sql: String) throws -> [String]? {
    var stmt: OpaquePointer?
    guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK else {
      throw ClosureError.denied
    }
    defer { sqlite3_finalize(stmt) }
    switch sqlite3_step(stmt) {
    case SQLITE_DONE: return nil
    case SQLITE_ROW:
      return (0..<sqlite3_column_count(stmt)).map { String(cString: sqlite3_column_text(stmt, $0)) }
    default: throw ClosureError.denied
    }
  }
}

func hex(_ data: Data) -> String { data.map { String(format: "%02x", $0) }.joined() }

func certificate(
  _ key: SecureEnclave.P256.Signing.PrivateKey, _ leaf: P256.Signing.PublicKey, _ kind: Int32
) throws -> Data {
  var root = key.publicKey.x963Representation.map { Int8(bitPattern: $0) }
  var point = leaf.x963Representation.map { Int8(bitPattern: $0) }
  var tbs = [Int8](repeating: 0, count: 2048)
  let size = templateTBS(&root, &point, kind, &tbs)
  guard size > 0 else { throw ClosureError.denied }
  let data = Data(tbs.prefix(Int(size)).map { UInt8(bitPattern: $0) })
  var sig = try key.signature(for: data).derRepresentation.map { Int8(bitPattern: $0) }
  let length = Int32(sig.count)
  var out = [Int8](repeating: 0, count: 3072)
  let n = assembleCertificate(&tbs, size, &sig, length, &out)
  guard n > 0 else { throw ClosureError.denied }
  return Data(out.prefix(Int(n)).map { UInt8(bitPattern: $0) })
}

@main struct Signer {
  static func transact(_ fd: Int32) throws -> Data {
    let admin = "org.uaetheria.spike-c2.management"
    let host = "org.uaetheria.spike-c2.supervisor"
    let management = authorizedPeer(fd, admin) == 1
    let principal = management ? admin : host
    func checkPeer() throws {
      guard authorizedPeer(fd, principal) == 1 else { throw ClosureError.denied }
    }
    try checkPeer()
    var bytes = [UInt8](repeating: 0, count: 8192)
    let n = receiveRequest(fd, &bytes, 8192)
    guard n > 0 else { throw ClosureError.denied }
    // Canonical fields separated by LF. No duplicate/optional keys or JSON parser ambiguity.
    let raw = Data(bytes.prefix(Int(n)))
    guard let text = String(data: raw, encoding: .utf8) else { throw ClosureError.denied }
    let fields = text.components(separatedBy: "\n")
    let root = try HostRoot()
    try checkPeer()
    let ledger = try Ledger(management && text == "bootstrap")
    var reply = Data("ok".utf8)
    if management {
      switch text {
      case "bootstrap":
        try ledger.exec(
          "CREATE TABLE policy(generation TEXT,pairing TEXT,operation TEXT,spki TEXT,state TEXT,until INTEGER,version TEXT); CREATE TABLE supervisor(instance TEXT); CREATE TABLE root_pin(spki TEXT); CREATE TABLE issued(key TEXT PRIMARY KEY,digest TEXT,cert TEXT)"
        )
        let instance = guardInstance(ClosureConfig.supervisor)
        guard instance != 0 else { throw ClosureError.denied }
        try ledger.exec("INSERT INTO supervisor VALUES('\(instance)')")
        let key = try root.bootstrap()
        try ledger.exec("INSERT INTO root_pin VALUES('\(hex(key.publicKey.derRepresentation))')")
        reply = try certificate(key, key.publicKey, 0)
        try ledger.exec(
          "INSERT INTO policy VALUES('\(ClosureConfig.generation)','\(ClosureConfig.pairing)','issue-client','\(ClosureConfig.spki)','active',unixepoch()+600,'1'),('\(ClosureConfig.generation)','\(ClosureConfig.pairing)','issue-host','\(ClosureConfig.hostSPKI)','active',unixepoch()+600,'1')"
        )
      case "outer-acl": try root.outerACL()
      case "pair-fresh":
        guard try ledger.row("SELECT count(*) FROM policy WHERE state!='retired'") == ["0"],
          try ledger.row(
            "SELECT count(*) FROM policy WHERE generation='\(ClosureConfig.nextGeneration)'") == [
              "0"
            ]
        else { throw ClosureError.denied }
        try ledger.exec(
          "INSERT INTO policy VALUES('\(ClosureConfig.nextGeneration)','\(ClosureConfig.nextPairing)','issue-client','\(ClosureConfig.spki)','active',unixepoch()+600,'1'),('\(ClosureConfig.nextGeneration)','\(ClosureConfig.nextPairing)','issue-host','\(ClosureConfig.hostSPKI)','active',unixepoch()+600,'1')"
        )
      case "attest":
        let key = try root.open()
        let nonce = Data(UUID().uuidString.utf8)
        guard try key.publicKey.isValidSignature(key.signature(for: nonce), for: nonce),
          try ledger.row("SELECT spki FROM root_pin") == [hex(key.publicKey.derRepresentation)]
        else { throw ClosureError.denied }
        reply = key.publicKey.derRepresentation
      case "rotate":
        try ledger.exec("UPDATE policy SET state='retired'")
        try root.remove()
        let replacement = try root.bootstrap()
        try ledger.exec(
          "UPDATE root_pin SET spki='\(hex(replacement.publicKey.derRepresentation))'")
        reply = try certificate(replacement, replacement.publicKey, 0)
      case "restore-check": try root.checkRestore()
      case "revoke", "quarantine", "expire":
        try ledger.exec(
          text == "expire" ? "UPDATE policy SET until=0" : "UPDATE policy SET state='\(text)'")
      case "retire":
        try ledger.exec("UPDATE policy SET state='retired'")
        try root.remove()
      default: throw ClosureError.denied
      }
    } else {
      guard fields.count == 6,
        fields[0] == "issue-client" || fields[0] == "issue-host",
        UUID(uuidString: fields[1])?.uuidString.lowercased() == fields[1],
        UUID(uuidString: fields[2])?.uuidString.lowercased() == fields[2],
        UUID(uuidString: fields[3])?.uuidString.lowercased() == fields[3],
        fields[4] == (fields[0] == "issue-client" ? ClosureConfig.spki : ClosureConfig.hostSPKI),
        fields[5] == "1",
        let spki = Data(base64Encoded: fields[4])
      else { throw ClosureError.denied }
      func active() throws {
        let instance = guardInstance(ClosureConfig.supervisor)
        guard instance != 0, try ledger.row("SELECT instance FROM supervisor") == [String(instance)]
        else { throw ClosureError.denied }
        guard
          try ledger.row(
            "SELECT state FROM policy WHERE generation='\(fields[2])' AND pairing='\(fields[3])' AND operation='\(fields[0])' AND spki='\(fields[4])' AND version='1' AND until>unixepoch()"
          ) == ["active"]
        else { throw ClosureError.denied }
      }
      let hardware = try root.open()
      guard
        try ledger.row("SELECT spki FROM root_pin") == [hex(hardware.publicKey.derRepresentation)]
      else { throw ClosureError.denied }
      try active()
      let digest = hex(Data(SHA256.hash(data: raw)))
      if let row = try ledger.row("SELECT digest,cert FROM issued WHERE key='\(fields[1])'") {
        guard row[0] == digest, let data = Data(base64Encoded: row[1]) else {
          throw ClosureError.denied
        }
        reply = data
      } else {
        reply = try certificate(
          hardware, P256.Signing.PublicKey(derRepresentation: spki),
          fields[0] == "issue-client" ? 2 : 1)
        #if CLOSURE_TEST_INTERLOCK
          if fields[1] == ClosureConfig.raceKey {
            let gate = URL(fileURLWithPath: ClosureConfig.ledger).deletingLastPathComponent()
            try Data().write(to: gate.appendingPathComponent("signed-in-transaction"))
            let deadline = ProcessInfo.processInfo.systemUptime + 1.0
            while !FileManager.default.fileExists(
              atPath: gate.appendingPathComponent("release").path)
            {
              guard ProcessInfo.processInfo.systemUptime < deadline else {
                throw ClosureError.denied
              }
              usleep(5000)
            }
          }
        #endif
        try ledger.exec(
          "INSERT INTO issued VALUES('\(fields[1])','\(digest)','\(reply.base64EncodedString())')")
      }
      try active()
    }
    try checkPeer()
    try ledger.exec("COMMIT")
    return reply
  }
  static func main() {
    guard ProcessInfo.processInfo.environment["C2_TEST_KEYCHAIN"] == ClosureConfig.keychain else {
      exit(2)
    }
    signal(SIGPIPE, SIG_IGN)
    let fd = acceptPeer()
    guard fd >= 0 else { exit(2) }
    defer { close(fd) }
    do {
      let reply = try transact(fd)
      _ = reply.withUnsafeBytes { writeFrame(fd, $0.baseAddress, UInt32(reply.count)) }
    } catch {
      fputs("signer denied \((error as NSError).code)\n", stderr)
      exit(1)
    }
  }
}
