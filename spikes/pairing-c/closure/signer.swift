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
      return try (0..<sqlite3_column_count(stmt)).map { index in
        guard let value = sqlite3_column_text(stmt, index) else { throw ClosureError.denied }
        return String(cString: value)
      }
    default: throw ClosureError.denied
    }
  }
}

func canonicalUUID(_ s: String) -> Bool {
  UUID(uuidString: s)?.uuidString.lowercased() == s
}
func payloadDigest(_ s: String) -> Bool {
  s.utf8.count == 64 && s.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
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
  struct Audit {
    var role = "unverified"
    var operation = "unknown"
    var generation = "unknown"
    var reason = "peer"
    let correlation = UUID().uuidString.lowercased()

    func persist(_ ledger: Ledger, _ outcome: String) throws {
      // Only closed enums, compiled constants and a local UUID enter audit rows.
      try ledger.exec("CREATE TABLE IF NOT EXISTS audit(run TEXT,generation TEXT,operation TEXT,principal TEXT,result TEXT,reason TEXT,correlation TEXT)")
      try ledger.exec("INSERT INTO audit VALUES('\(ClosureConfig.generation)','\(generation)','\(operation)','\(role)','\(outcome)','\(reason)','\(correlation)')")
      try ledger.exec("DELETE FROM audit WHERE rowid <= (SELECT rowid FROM audit ORDER BY rowid DESC LIMIT 1 OFFSET 256)")
    }
  }
  static func transact(_ fd: Int32, _ audit: inout Audit) throws -> Data {
    let admin = "org.uaetheria.spike-c2.management"
    let host = "org.uaetheria.spike-c2.supervisor"
    let management = authorizedPeer(fd, admin) == 1
    let principal = management ? admin : host
    func checkPeer() throws {
      guard authorizedPeer(fd, principal) == 1 else { throw ClosureError.denied }
    }
    try checkPeer()
    audit.role = principal
    audit.reason = "frame"
    var bytes = [UInt8](repeating: 0, count: 8192)
    let n = receiveRequest(fd, &bytes, 8192)
    guard n > 0 else { throw ClosureError.denied }
    // Canonical fields separated by LF. No duplicate/optional keys or JSON parser ambiguity.
    let raw = Data(bytes.prefix(Int(n)))
    guard let text = String(data: raw, encoding: .utf8) else { throw ClosureError.denied }
    let fields = text.components(separatedBy: "\n")
    let operations = ["bootstrap","bind-verified","outer-acl","pair-fresh","attest","rotate","restore-check","revoke","quarantine","expire","retire","issue-client","issue-host"]
    if let op = fields.first, operations.contains(op) { audit.operation = op }
    audit.generation = fields.dropFirst().prefix(2).first(where: {
      $0 == ClosureConfig.generation || $0 == ClosureConfig.nextGeneration
    }) ?? "unknown"
    audit.reason = "policy"
    let root = try HostRoot()
    try checkPeer()
    let ledger = try Ledger(management && text == "bootstrap")
    var reply = Data("ok".utf8)
    if management {
      guard fields.count == 1 || fields.first == "bind-verified" else { throw ClosureError.denied }
      switch fields.first {
      case "bind-verified":
        // A sealed management caller records a proof already validated by the Authority.
        guard fields.count == 6, canonicalUUID(fields[1]), canonicalUUID(fields[2]),
          canonicalUUID(fields[3]), payloadDigest(fields[4]), fields[5] == ClosureConfig.spki,
          try ledger.row(
            "SELECT state FROM policy WHERE generation='\(fields[1])' AND pairing='\(fields[2])' AND operation='issue-client' AND spki='\(fields[5])' AND until>unixepoch()"
          ) == ["active"]
        else { throw ClosureError.denied }
        if let existing = try ledger.row(
          "SELECT generation,pairing,payload,spki,current FROM grant_history WHERE challenge='\(fields[3])'"
        ) {
          guard existing == [fields[1], fields[2], fields[4], fields[5], "1"] else {
            throw ClosureError.denied
          }
        } else {
          try ledger.exec(
            "UPDATE grant_history SET current=0 WHERE generation='\(fields[1])' AND pairing='\(fields[2])'; INSERT INTO grant_history VALUES('\(fields[3])','\(fields[1])','\(fields[2])','\(fields[4])','\(fields[5])',1)"
          )
        }

      case "bootstrap":
        try ledger.exec(
          "CREATE TABLE policy(generation TEXT,pairing TEXT,operation TEXT,spki TEXT,state TEXT,until INTEGER,version TEXT); CREATE TABLE supervisor(instance TEXT); CREATE TABLE root_pin(spki TEXT); CREATE TABLE issued(key TEXT PRIMARY KEY,digest TEXT,cert TEXT,generation TEXT,operation TEXT,issued_at INTEGER); CREATE TABLE grant_history(challenge TEXT PRIMARY KEY,generation TEXT,pairing TEXT,payload TEXT,spki TEXT,current INTEGER)"
        )
        let instance = guardInstance(ClosureConfig.supervisor)
        guard instance != 0 else { throw ClosureError.denied }
        try ledger.exec("INSERT INTO supervisor VALUES('\(instance)')")
        let key = try root.bootstrap()
        try ledger.exec("INSERT INTO root_pin VALUES('\(hex(key.publicKey.derRepresentation))')")
        reply = try certificate(key, key.publicKey, 0)
        try ledger.exec(
          "INSERT INTO policy VALUES('\(ClosureConfig.generation)','\(ClosureConfig.pairing)','issue-client','\(ClosureConfig.spki)','active',unixepoch()+600,'2'),('\(ClosureConfig.generation)','\(ClosureConfig.pairing)','issue-host','\(ClosureConfig.hostSPKI)','active',unixepoch()+600,'2')"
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
          "INSERT INTO policy VALUES('\(ClosureConfig.nextGeneration)','\(ClosureConfig.nextPairing)','issue-client','\(ClosureConfig.spki)','active',unixepoch()+600,'2'),('\(ClosureConfig.nextGeneration)','\(ClosureConfig.nextPairing)','issue-host','\(ClosureConfig.hostSPKI)','active',unixepoch()+600,'2')"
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
      guard fields.count == 8,
        fields[0] == "issue-client" || fields[0] == "issue-host",
        UUID(uuidString: fields[1])?.uuidString.lowercased() == fields[1],
        UUID(uuidString: fields[2])?.uuidString.lowercased() == fields[2],
        UUID(uuidString: fields[3])?.uuidString.lowercased() == fields[3],
        fields[4] == (fields[0] == "issue-client" ? ClosureConfig.spki : ClosureConfig.hostSPKI),
        fields[5] == "2",
        let spki = Data(base64Encoded: fields[4])
      else { throw ClosureError.denied }
      func active() throws {
        let instance = guardInstance(ClosureConfig.supervisor)
        guard instance != 0, try ledger.row("SELECT instance FROM supervisor") == [String(instance)]
        else { throw ClosureError.denied }
        guard
          try ledger.row(
            "SELECT state FROM policy WHERE generation='\(fields[2])' AND pairing='\(fields[3])' AND operation='\(fields[0])' AND spki='\(fields[4])' AND version='2' AND until>unixepoch()"
          ) == ["active"]
        else { throw ClosureError.denied }
      }
      if fields[0] == "issue-client" {
        guard canonicalUUID(fields[6]), payloadDigest(fields[7]),
          try ledger.row(
            "SELECT current FROM grant_history WHERE generation='\(fields[2])' AND pairing='\(fields[3])' AND spki='\(fields[4])' AND challenge='\(fields[6])' AND payload='\(fields[7])'"
          ) == ["1"]
        else { throw ClosureError.denied }
      } else {
        guard fields[6] == "host-bootstrap", fields[7] == "-" else { throw ClosureError.denied }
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
        // Count committed new serials under the same write lock. Lost-response retries are free.
        audit.reason = "limit"
        let budget = fields[0] == "issue-host" ? 2 : 6
        guard
          let counts = try ledger.row(
            "SELECT count(*),count(CASE WHEN issued_at >= unixepoch()-60 THEN 1 END) FROM issued WHERE generation='\(fields[2])' AND operation='\(fields[0])'"
          ),
          let total = Int(counts[0]), let recent = Int(counts[1]), total < 12, recent < budget
        else { throw ClosureError.denied }
        audit.reason = "issue-transaction"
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
          "INSERT INTO issued VALUES('\(fields[1])','\(digest)','\(reply.base64EncodedString())','\(fields[2])','\(fields[0])',unixepoch())"
        )
      }
      try active()
    }
    try checkPeer()
    audit.reason = "commit"
    try audit.persist(ledger, "accepted")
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
    var audit = Audit()
    do {
      let reply = try transact(fd, &audit)
      _ = reply.withUnsafeBytes { writeFrame(fd, $0.baseAddress, UInt32(reply.count)) }
    } catch {
      do {
        let failed = try Ledger(true)
        try audit.persist(failed, "denied")
        try failed.exec("COMMIT")
      } catch { fputs("audit unavailable\n", stderr) }
      fputs("signer denied\n", stderr)
      exit(1)
    }
  }
}
