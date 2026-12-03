import Foundation
import Security

@main struct MacProbe {
  static func main() throws {
    SecKeychainSetUserInteractionAllowed(false)
    let folder = URL(fileURLWithPath: CommandLine.arguments[1])
    let inputs = try JSONDecoder().decode(
      Inputs.self, from: Data(contentsOf: folder.appendingPathComponent("inputs.json")))
    let result = try probe(
      inputs, mode: CommandLine.arguments[2], marker: folder.appendingPathComponent("marker"))
    print(
      String(
        decoding: try JSONSerialization.data(withJSONObject: result, options: .sortedKeys),
        as: UTF8.self))
  }
}
