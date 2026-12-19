import AppKit

private func testMotion() throws {
    let idle = Signal(state: .idle, gaze: nil)
    var spring = Spring()
    var overshoot = false
    for _ in 0..<240 {
        spring.advance(target: 1, omega: 12, damping: 0.45, dt: 1/120)
        overshoot = overshoot || spring.value > 1.01
    }
    try require(overshoot && abs(spring.value - 1) < 0.001, "spring response")
    try require(Signal.pointer(.nan, 0) == nil && Signal.pointer(1.01, 0) == nil, "pointer range")
    var driver = Driver()
    var blink = 0.0, speech = 0.0, hair = 0.0, drop = 0.0
    for i in 0..<2160 {
        let t = Double(i)/120
        let p = driver.step(t, .demo(t), reduce: false)
        try require(p.uniforms.allSatisfy { v in (0..<4).allSatisfy { abs(v[$0]) <= 1 } }, "pose bounds")
        if Intent.demo(t) != .speaking { try require(p.mouth == 0, "speech leaked") }
        blink = max(blink, p.blink)
        speech = max(speech, p.mouth)
        hair = max(hair, abs(p.hair))
        drop = max(drop, abs(p.pendant))
    }
    try require(blink == 1 && speech > 0.65 && hair > 0.01 && drop > 0.02, "missing movement")
    let freeze = driver.step(18, idle, reduce: true)
    try require(freeze == Pose(), "reduced motion did not reset")
    try require(driver.step(18.1, idle, reduce: false) == freeze, "resume jumped")
    let right = Signal(state: .listening, gaze: SIMD2(1, -0.5))
    let p = driver.step(18.12, right, reduce: false)
    try require(p.x > 0 && p.x < 1 && p.y < 0 && p.brow > 0 && p.brow < 0.38, "continuous input")
    try require(driver.step(17, idle, reduce: false) == p, "stale clock")
    try require(driver.step(19, idle, reduce: false).hair == 0, "long gap")
    for i in 0..<90 {
        _ = driver.step(19 + Double(i)/30, Signal(state: .idle, gaze: SIMD2(.nan,.infinity)), reduce: false)
    }
    try require(driver.pose.x == 0 && driver.pose.y == 0, "invalid gaze")
}

private func testPixels(_ gpu: Renderer) throws {
    let neutral = try gpu.pixels(Pose())
    func alpha(_ x: Int, _ y: Int) -> UInt8 { neutral[(y*300+x)*4+3] }
    try require((0..<400).allSatisfy { alpha(0,$0) == 0 && alpha(299,$0) == 0 }, "side clipping")
    try require((0..<300).allSatisfy { alpha($0,0) == 0 }, "crown clipping")
    try require(alpha(150,140) == 255 && alpha(150,399) == 255, "head/torso coverage")
    try require(try gpu.pixels(Pose(), scale: 2).count == 600*800*4, "2x output")
    for z in 0..<8 {
        let layer = try gpu.pixels(Pose(), layers: z..<(z+1))
        try require(stride(from: 3, to: layer.count, by: 4).contains { layer[$0] == 255 }, "empty part \(z)")
    }
    func change(_ layer: Int, _ pose: Pose, _ area: CGRect) throws {
        let base = try gpu.pixels(Pose(), layers: layer..<(layer+1))
        let fresh = try gpu.pixels(pose, layers: layer..<(layer+1))
        var changed = 0
        for y in Int(area.minY)..<Int(area.maxY) {
            for x in Int(area.minX)..<Int(area.maxX) {
                let i = (300*y+x)*4
                if base[i..<(i+4)] != fresh[i..<(i+4)] { changed += 1 }
            }
        }
        try require(changed > 30, "expected local movement in layer \(layer)")
    }
    try change(1, Pose(breath: 1), CGRect(x: 118, y: 219, width: 64, height: 48))
    try change(2, Pose(breath: 1), CGRect(x: 30, y: 218, width: 240, height: 91))
    try change(4, Pose(x: 1, y: -1), CGRect(x: 100, y: 134, width: 100, height: 22))
    try change(4, Pose(brow: 1), CGRect(x: 94, y: 110, width: 110, height: 20))
    let closed = try gpu.pixels(Pose(blink: 1), layers: 4..<5)
    for x in [119,181] {
        try require(closed[(140*300+x)*4+3] == 0 && closed[(149*300+x)*4+3] > 200, "closed lid")
    }
    try change(5, Pose(mouth: 1), CGRect(x: 130, y: 174, width: 40, height: 30))
    try change(6, Pose(hair: 0.08), CGRect(x: 43, y: 155, width: 214, height: 80))
    try change(7, Pose(pendant: 0.2), CGRect(x: 190, y: 120, width: 62, height: 60))
    try require(try gpu.pixels(Pose()) == neutral, "neutral replay")
}

func tests(_ renderer: Renderer) throws {
    try testMotion()
    try testPixels(renderer)
    print("PASS motion, isolated layers, masks, transparency and neutral replay on \(renderer.device.name)")
}

// One sample per input state, for inspection only. Never used for playback.
func exportSamples(_ gpu: Renderer, directory: URL) throws {
    var driver = Driver()
    for frame in 0..<540 {
        let t = Double(frame)/30
        let pose = driver.step(t, Signal.demo(t), reduce: false)
        guard frame % 90 == 9 else { continue }
        let data = try Data(gpu.pixels(pose))
        let info = CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue
        guard let source = CGDataProvider(data: data as CFData),
              let image = CGImage(width: 300, height: 400, bitsPerComponent: 8, bitsPerPixel: 32,
                          bytesPerRow: 1200, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                          bitmapInfo: CGBitmapInfo(rawValue: info), provider: source, decode: nil,
                          shouldInterpolate: false, intent: .defaultIntent),
              let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
        else { throw Failure("sample export") }
        let name = Intent.demo(t).rawValue + ".png"
        try png.write(to: directory.appendingPathComponent(name), options: .withoutOverwriting)
    }
}
