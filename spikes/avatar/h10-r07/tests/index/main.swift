import Foundation

let fm = FileManager.default
let dir = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
let index = dir.appendingPathComponent("fast/index.v1")
try fm.createDirectory(at: index.deletingLastPathComponent(), withIntermediateDirectories: true)
defer { try? fm.removeItem(at: dir) }
for count in [1, 180, 600] {
    let rows = (0..<count).map { i -> [String: Any] in
        ["tick": i + 390, "file": "\(i + 390).png", "hash": String(format: "%064x", i)]
    }
    let manifest: [String: Any] = [
        "width": 600, "height": 800, "rate": 60, "frames": rows,
        "origin": "topLeft", "alpha": "straight", "color": "sRGB"
    ]
    let data = try JSONSerialization.data(withJSONObject: manifest)
    try data.write(to: dir.appendingPathComponent("clip.json"))
    let clip = try Portrait.load(dir)
    try clip.writeIndex(dir)
    guard let fast = Portrait.compact(dir, manifest: data) else { fatalError("valid index") }
    precondition(fast.frames.count == count)
    for i in fast.frames.indices.reversed() {
        let a = clip.frames[i], b = fast.frames[i]
        precondition(a.hash == b.hash && a.file == b.file && a.tick == b.tick)
    }
    precondition(Portrait.compact(dir, manifest: data + Data([32])) == nil)
    var bytes = try Data(contentsOf: index)
    bytes[bytes.count - 1] = 0
    try bytes.write(to: index)
    precondition(Portrait.compact(dir, manifest: data) == nil)
    let fallback = try Portrait.load(dir, accelerated: true)
    precondition(fallback.frames.last?.hash == clip.frames.last?.hash)
    try bytes.dropLast().write(to: index)
    precondition(Portrait.compact(dir, manifest: data) == nil)
    print("PASS", count, "entries, reverse access, stale manifest, malformed index and fallback")
}
