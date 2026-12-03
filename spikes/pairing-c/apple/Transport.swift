import Foundation
import Network
import Security

enum Failure: Error {
  case input, key, trust, transport
  case status(OSStatus)
}
typealias Fields = [String: String]

struct Transport {
  let endpoint: NWEndpoint
  let dns: String
  let anchor: SecCertificate
  func call(_ route: String, _ body: Fields, identity: SecIdentity? = nil) throws -> Fields {
    let queue = DispatchQueue(label: "spike-c.installation")
    let done = DispatchSemaphore(value: 0)
    let params = parameters(dns: dns, anchor: anchor, queue: queue, identity: identity) { _ in
      done.signal()
    }
    let conn = NWConnection(to: endpoint, using: params)
    let data = try JSONSerialization.data(withJSONObject: ["route": route, "body": body])
    guard data.count <= 8192 else { throw Failure.input }
    var size = UInt32(data.count).bigEndian
    let frame = withUnsafeBytes(of: &size) { Data($0) } + data
    var answer: Fields?
    conn.stateUpdateHandler = { state in
      switch state {
      case .ready:
        conn.send(
          content: frame,
          completion: .contentProcessed { err in
            guard err == nil else {
              done.signal()
              return
            }
            conn.receive(minimumIncompleteLength: 4, maximumLength: 4) { header, _, _, err in
              guard err == nil, let header, header.count == 4 else {
                done.signal()
                return
              }
              let n = header.reduce(0) { ($0 << 8) | Int($1) }
              guard (1...8192).contains(n) else {
                done.signal()
                return
              }
              conn.receive(minimumIncompleteLength: n, maximumLength: n) { body, _, _, err in
                if err == nil, let body, body.count == n {
                  answer = try? JSONDecoder().decode(Fields.self, from: body)
                }
                done.signal()
              }
            }
          })
      case .failed: done.signal()
      default: break
      }
    }
    conn.start(queue: queue)
    _ = done.wait(timeout: .now() + 5)
    return try queue.sync {
      conn.stateUpdateHandler = nil
      conn.cancel()
      guard let answer else { throw Failure.transport }
      return answer
    }
  }
}
